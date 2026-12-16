"""Two resumable stages, each committing one document at a time.

1. process_archive: inventory and text extraction (bounded parallel work).
2. run_ai: classification, fields and summary with the local model, one at a time.
"""
import gzip
import json
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

from sqlalchemy import select

from backend import config
from backend.ai.classification import classify_document, excerpt
from backend.ai.field_extraction import extract_fields
from backend.ai import llm
from backend.ai.ollama_client import AIError
from backend.ai.rules import classify as apply_rules
from backend.ai.summarization import summarise
from backend.archive.source import walk_source
from backend.database.models import Archive, Document
from backend.extraction.extraction_router import extract
from backend.monitoring.log import log
from backend.validation import confidence as check


def _store(sha: str):
    return config.DATA / "extracted" / f"{sha}.json.gz"


def _extract_one(path: str, data: bytes, sha: str) -> dict:
    """Runs in a worker process. Saves the full content, returns the record fields."""
    started = time.time()
    result = extract(path, data)
    fields = {"extension": result.extension, "detected_type": result.detected_type,
              "method": result.method or None, "pages": result.total_pages,
              "extract_seconds": round(time.time() - started, 2)}
    if result.status == "ok":
        with gzip.open(_store(sha), "wt") as f:
            json.dump(result.to_dict(), f)
        return {**fields, "status": "extracted", "reason": None}
    return {**fields, "status": "failed" if result.status == "failed" else "needs_review", "reason": result.error}


def process_archive(Session, archive_id: int, workers: int | None = None, every: int = 1, limit: int = 0) -> None:
    """every/limit take a spread-out sample of the archive for a pilot."""
    workers = workers or config.EXTRACT_WORKERS
    with Session() as db:
        archive = db.get(Archive, archive_id)
        archive.status, archive.error = "running", None
        db.commit()
        done = frozenset(db.scalars(select(Document.path).where(Document.archive_id == archive_id)))
        number, seen_files, taken, waiting = len(done), 0, 0, {}
        first_copy = dict(db.execute(select(Document.sha256, Document.identifier).where(
            Document.duplicate_of.is_(None), Document.sha256.is_not(None))).all())

        def save(record, **fields):
            db.add(Document(**record, **fields))
            db.commit()
            if (n := int(record["identifier"][-6:])) % 200 == 0:
                log.info("extract: %s files", n)

        def collect(block):
            ready = wait(waiting, return_when=block)[0] if waiting else []
            for future in ready:
                record = waiting.pop(future)
                try:
                    fields = future.result()
                except Exception as exc:
                    fields = {"status": "failed", "reason": f"Reader stopped: {type(exc).__name__}"}
                save(record, **fields)

        pool = ProcessPoolExecutor(workers, max_tasks_per_child=50) if workers > 1 else None
        try:
            for entry in walk_source(archive.location, done=done):
                if every > 1 or limit:
                    if entry.skip:
                        continue
                    seen_files += 1
                    if (seen_files - 1) % every:
                        continue
                    if limit and taken >= limit:
                        break
                    taken += 1
                number += 1
                record = {"archive_id": archive_id, "identifier": f"Z{archive_id:03d}-{number:06d}",
                          "path": entry.path, "size": entry.size, "sha256": entry.sha256}
                if entry.skip or entry.error:
                    save(record, status="skipped" if entry.skip else "failed", reason=entry.skip or entry.error)
                elif entry.sha256 in first_copy:
                    save(record, status="duplicate", reason="Same content as another file",
                         duplicate_of=first_copy[entry.sha256])
                else:
                    first_copy[entry.sha256] = record["identifier"]
                    if pool:
                        waiting[pool.submit(_extract_one, entry.path, entry.data, entry.sha256)] = record
                        while len(waiting) >= workers * 2:
                            collect(FIRST_COMPLETED)
                    else:
                        save(record, **_extract_one(entry.path, entry.data, entry.sha256))
            while waiting:
                collect(FIRST_COMPLETED)
            archive.status = "completed"
        except Exception as exc:
            db.rollback()
            archive = db.get(Archive, archive_id)
            archive.status, archive.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        finally:
            if pool:
                pool.shutdown(cancel_futures=True)
        db.commit()


def analyse_with_ai(content: dict) -> dict:
    pages = content["pages"]
    full = "\n".join(p["text"] for p in pages)
    text, cut = excerpt(pages)
    rule = apply_rules(full)
    llm.reset_used()
    answer = classify_document(text)
    evidence = [e for e in answer.evidence if check.pages_containing(e, pages)]
    doc_type, level, review, reason = check.decide(
        answer.document_type, answer.confidence, len(evidence), rule.doc_type, rule.firm, rule.reason)
    fields, refs, dropped = check.verify_fields(extract_fields(text), pages)
    summary = summarise(text, doc_type or "Unknown")
    notes = [reason]
    if dropped:
        notes.append(f"removed values not found in the text: {', '.join(dropped)}")
    if bad := check.unsupported_numbers(summary, full):
        review = True
        notes.append(f"summary has {len(bad)} number(s) not found in the text")
    review = review or not summary
    if not 70 <= len(summary.split()) <= 140:
        notes.append(f"summary is {len(summary.split())} words")
    if cut or content.get("metadata", {}).get("pages_read"):
        notes.append("AI read only part of this long document")
        if level == "High":
            level = "Medium"
    models = sorted(set(llm.used()))
    notes.append("AI: " + " and ".join(models))
    page_refs = sorted({n for e in evidence for n in check.pages_containing(e, pages) if n}
                       | {n for ns in refs.values() for n in ns})
    return {"doc_type": doc_type, "confidence": level, "topic": answer.topic, "summary": summary,
            "evidence": json.dumps(evidence), "fields": json.dumps(fields),
            "page_refs": ", ".join(map(str, page_refs[:15])),
            "status": "needs_review" if review else "classified", "reason": "; ".join(notes)}


def run_ai(Session, limit: int = 0) -> int:
    with Session() as db:
        query = select(Document.id).where(Document.status == "extracted").order_by(Document.id)
        ids = list(db.scalars(query.limit(limit) if limit else query))
        for count, doc_id in enumerate(ids, 1):
            doc = db.get(Document, doc_id)
            started = time.time()
            try:
                with gzip.open(_store(doc.sha256), "rt") as f:
                    result = analyse_with_ai(json.load(f))
            except AIError as exc:
                result = {"status": "needs_review", "reason": str(exc)}
            except OSError:
                result = {"status": "failed", "reason": "Saved text is missing"}
            for key, value in result.items():
                setattr(doc, key, value)
            doc.ai_seconds = round(time.time() - started, 1)
            db.commit()
            log.info("ai %s/%s %s %s %.0fs", count, len(ids), doc.identifier, doc.status, doc.ai_seconds)
    return len(ids)

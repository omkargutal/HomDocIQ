"""Two resumable stages, each committing one document at a time, and run_archive, which runs them
side by side so the AI works on the first documents while later files are still being read.

1. process_archive: inventory and text extraction. Files are fetched DOWNLOAD_WORKERS at a time
   (threads: the network is the wait), then read EXTRACT_WORKERS at a time (processes: OCR is CPU).
   A pilot sample (every/limit) is chosen before anything is downloaded.
2. run_ai: classification, fields and summary, AI_WORKERS documents at a time.

Both take optional settings from a flow (backend/flows.py), a progress callback and a stop check,
which the flow runner uses; the command line uses the defaults.
"""
import gzip
import json
import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, wait

from sqlalchemy import or_, select

from backend import config
from backend.ai.analysis import analyse_details, analyse_document
from backend.ai.classification import classify_document, excerpt
from backend.ai.field_extraction import extract_fields
from backend.ai import llm
from backend.ai.ollama_client import AIError
from backend.ai import taxonomy
from backend.ai.rules import classify as apply_rules
from backend.ai.summarization import summarise
from backend.archive.source import walk_source
from backend.archive.zip_extractor import fill
from backend.database.models import Archive, Document
from backend.extraction.extraction_router import extract
from backend.monitoring.log import log
from backend.validation import confidence as check


def _store(sha: str):
    return config.DATA / "extracted" / f"{sha}.json.gz"


def _extract_one(path: str, data: bytes, sha: str, options: dict | None = None) -> dict:
    """Runs in a worker process. Saves the full content, returns the record fields."""
    started = time.time()
    result = extract(path, data, options)
    fields = {"extension": result.extension, "detected_type": result.detected_type,
              "method": result.method or None, "pages": result.total_pages,
              "extract_seconds": round(time.time() - started, 2)}
    if result.status == "ok":
        with gzip.open(_store(sha), "wt") as f:
            json.dump(result.to_dict(), f)
        return {**fields, "status": "extracted", "reason": None}
    return {**fields, "status": "failed" if result.status == "failed" else "needs_review", "reason": result.error}


def _sample(entries, every: int, limit: int):
    """A spread-out pilot sample: every `every`-th document, at most `limit`. Decided from names and
    sizes only, so the files left out are never downloaded."""
    if every <= 1 and not limit:
        yield from entries
        return
    seen = taken = 0
    for entry in entries:
        if entry.skip:
            continue
        seen += 1
        if (seen - 1) % every:
            continue
        if limit and taken >= limit:
            return
        taken += 1
        yield entry


def _fetched(entries, workers: int, budget: int):
    """The entries in order, with their bytes, fetching up to `workers` at once and holding at most
    about `budget` bytes ahead of the reader."""
    if workers <= 1:
        for entry in entries:
            yield fill(entry)
        return
    pool = ThreadPoolExecutor(workers, thread_name_prefix="fetch")
    window, held = deque(), 0
    try:
        for entry in entries:
            if entry.load:
                window.append((entry, pool.submit(fill, entry)))
                held += entry.size
            else:
                window.append((entry, None))
            while window and (len(window) >= workers * 2 or held > budget
                              or window[0][1] is None or window[0][1].done()):
                first, future = window.popleft()
                if future:
                    future.result()            # a lost sign-in stops the run here
                    held -= first.size
                yield first
        while window:
            first, future = window.popleft()
            if future:
                future.result()
            yield first
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def process_archive(Session, archive_id: int, workers: int | None = None, every: int = 1, limit: int = 0,
                    options: dict | None = None, on_progress=None, should_stop=None) -> None:
    """every/limit take a spread-out sample of the archive for a pilot.

    options: extraction settings from a flow. on_progress(files recorded so far) is called after each
    file. should_stop() is checked before each file; when it is true the archive is left "stopped" and
    a later run continues where this one stopped."""
    workers = workers or config.EXTRACT_WORKERS
    with Session() as db:
        archive = db.get(Archive, archive_id)
        archive.status, archive.error = "running", None
        db.commit()
        done = frozenset(db.scalars(select(Document.path).where(Document.archive_id == archive_id)))
        number, waiting = len(done), {}
        first_copy = dict(db.execute(select(Document.sha256, Document.identifier).where(
            Document.duplicate_of.is_(None), Document.sha256.is_not(None))).all())

        recorded = len(done)

        def save(record, **fields):
            nonlocal recorded
            db.add(Document(**record, **fields))
            db.commit()
            recorded += 1
            if on_progress:
                on_progress(recorded)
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
        entries = None
        try:
            stopped = False
            entries = _fetched(_sample(walk_source(archive.location, done=done, lazy=True), every, limit),
                               config.DOWNLOAD_WORKERS, config.PREFETCH_MB * 2**20)
            for entry in entries:
                if should_stop and should_stop():
                    stopped = True
                    break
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
                        waiting[pool.submit(_extract_one, entry.path, entry.data, entry.sha256, options)] = record
                        while len(waiting) >= workers * 2:
                            collect(FIRST_COMPLETED)
                    else:
                        save(record, **_extract_one(entry.path, entry.data, entry.sha256, options))
            while waiting:
                collect(FIRST_COMPLETED)
            archive.status = "stopped" if stopped else "completed"
        except Exception as exc:
            db.rollback()
            archive = db.get(Archive, archive_id)
            archive.status, archive.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        finally:
            if entries is not None:
                entries.close()             # stop the downloads that are still running
            if pool:
                pool.shutdown(cancel_futures=True)
        db.commit()


# What a flow's AI steps chose (see backend/flows.py). The default runs every AI step.
DEFAULT_AI = {"provider": None, "max_chars": 0, "fields": "", "summary": "", "strip_unfound": True}


def analyse_with_ai(content: dict, options: dict | None = None) -> dict:
    """options: provider and max_chars for the Document type step; fields and summary are the
    provider for those steps ("" = the default AI, None = step not in the flow)."""
    opts = {**DEFAULT_AI, **(options or {})}
    pages = content["pages"]
    full = "\n".join(p["text"] for p in pages)
    text, cut = excerpt(pages, opts["max_chars"])
    rule = apply_rules(full)
    llm.reset_used()
    same_ai = (opts["fields"] is not None and opts["summary"] is not None
               and (opts["fields"] or None) == (opts["summary"] or None) == opts["provider"])
    calls = config.AI_CALLS if same_ai else 3      # fewer calls: the server reads the text fewer times
    if calls == 1:
        answer = analyse_document(text, provider=opts["provider"])
    else:
        answer = classify_document(text, provider=opts["provider"])
    evidence = [e for e in answer.evidence if check.pages_containing(e, pages)]
    named = answer.resolved       # the one correct "Group (Type)" for what the AI said
    doc_type, level, review, reason = check.decide(
        named.label, answer.confidence, len(evidence), rule.doc_type, rule.firm, rule.reason,
        ai_known=named.known or named.unknown)
    notes = [reason]
    if named.note:
        notes.append(named.note)
    if doc_type == named.label and not named.known and not named.unknown:
        taxonomy.record_new_type(named, answer.topic)
    details = answer if calls == 1 else None
    if calls == 2:
        try:
            details = analyse_details(text, doc_type or "Unknown", provider=opts["provider"])
        except AIError as exc:          # for example cut off at the length limit: ask the two separately
            if "unusable" not in str(exc):
                raise
            details = None
    fields, refs = {}, {}
    if opts["fields"] is not None:
        found = details.fields.model_dump() if details else extract_fields(text, provider=opts["fields"] or None)
        if opts["strip_unfound"]:
            fields, refs, dropped = check.verify_fields(found, pages)
            if dropped:
                notes.append(f"removed values not found in the text: {', '.join(dropped)}")
        else:
            fields = {k: v.strip() for k, v in found.items() if (v or "").strip()}
    summary = ""
    if opts["summary"] is not None:
        summary = " ".join(details.summary.split()) if details else ""
        if not summary:
            summary = summarise(text, doc_type or "Unknown", provider=opts["summary"] or None)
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


# Documents the AI could not do because the server did not answer; a later run tries them again.
RETRY_REASON = "AI server unreachable%"


def _analyse_saved(sha: str, options: dict | None) -> dict:
    """Runs in an AI thread: the saved text of one document through the AI steps."""
    started = time.time()
    try:
        with gzip.open(_store(sha), "rt") as f:
            result = analyse_with_ai(json.load(f), options)
    except AIError as exc:
        result = {"status": "needs_review", "reason": str(exc)}
    except OSError:
        result = {"status": "failed", "reason": "Saved text is missing"}
    result["ai_seconds"] = round(time.time() - started, 1)
    return result


def run_ai(Session, limit: int = 0, archive_id: int | None = None, options: dict | None = None,
           on_progress=None, should_stop=None, follow=None, workers: int | None = None) -> int:
    """AI for documents waiting after extraction (and those the AI server missed before): all of them,
    or one archive's, AI_WORKERS at a time. Returns how many were done.

    on_progress(done, total) after each; should_stop() is checked before each is started.
    follow(): while it returns True, also wait for documents still being extracted (run_archive)."""
    workers = max(1, workers or config.AI_WORKERS)
    query = select(Document.id, Document.sha256).where(or_(
        Document.status == "extracted",
        (Document.status == "needs_review") & Document.reason.like(RETRY_REASON))).order_by(Document.id)
    if archive_id is not None:
        query = query.where(Document.archive_id == archive_id)
    pool = ThreadPoolExecutor(workers, thread_name_prefix="ai")
    pending, todo = {}, deque()
    last_id, queued, count, misses = 0, 0, 0, 0
    with Session() as db:
        try:
            while True:
                if not todo and (not limit or queued < limit):
                    reading = bool(follow and follow())        # read before the query: nothing is missed
                    rows = db.execute(query.where(Document.id > last_id)).all()
                    if limit:
                        rows = rows[:limit - queued]
                    if rows:
                        todo.extend(rows)
                        last_id, queued = rows[-1][0], queued + len(rows)
                    elif not pending and not reading:
                        break
                stopping = bool(should_stop and should_stop())
                if stopping:
                    todo.clear()
                if misses >= workers * 3:                       # the server is not answering at all
                    log.warning("ai: the AI server did not answer %s documents in a row; stopping. "
                                "Run again to continue.", misses)
                    todo.clear()
                    stopping = True
                while todo and len(pending) < workers:
                    doc_id, sha = todo.popleft()
                    pending[pool.submit(_analyse_saved, sha, options)] = doc_id
                if not pending:
                    if stopping or (limit and queued >= limit and not todo):
                        break
                    time.sleep(1)                               # waiting for extraction
                    continue
                for future in wait(pending, timeout=1, return_when=FIRST_COMPLETED)[0]:
                    doc = db.get(Document, pending.pop(future))
                    result = future.result()
                    for key, value in result.items():
                        setattr(doc, key, value)
                    db.commit()
                    count += 1
                    misses = misses + 1 if (result.get("reason") or "").startswith("AI server") else 0
                    total = count + len(pending) + len(todo)
                    log.info("ai %s/%s %s %s %.0fs", count, total, doc.identifier, doc.status, doc.ai_seconds)
                    if on_progress:
                        on_progress(count, total)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    return count


def run_archive(Session, archive_id: int, ai: bool = True, read: dict | None = None,
                ai_options: dict | None = None, on_read=None, on_ai=None, on_read_done=None,
                should_stop=None) -> int:
    """Read the archive and run the AI at the same time: the AI starts on the first documents while
    the rest are downloaded and read. Returns how many documents the AI did.

    read: process_archive settings (workers, every, limit, options). on_read(n), on_ai(done, total)
    report progress; on_read_done() is called once reading has finished."""
    read = read or {}
    if not ai:
        process_archive(Session, archive_id, on_progress=on_read, should_stop=should_stop, **read)
        if on_read_done:
            on_read_done()
        return 0
    errors = []

    def reading():
        try:
            process_archive(Session, archive_id, on_progress=on_read, should_stop=should_stop, **read)
        except BaseException as exc:          # shown by the caller; the AI still finishes what was read
            errors.append(exc)
        finally:
            if on_read_done:
                on_read_done()

    reader = threading.Thread(target=reading, name="read", daemon=True)
    reader.start()
    try:
        done = run_ai(Session, archive_id=archive_id, options=ai_options, on_progress=on_ai,
                      should_stop=should_stop, follow=reader.is_alive)
    finally:
        reader.join()
    if errors:
        raise errors[0]
    return done

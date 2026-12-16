"""Stage A: what kind of document is it?"""
from backend import config
from backend.ai.llm import ask
from backend.validation.schema_validator import TYPES, ClassificationAnswer


def excerpt(pages: list, limit: int = 0) -> tuple[str, bool]:
    """Text with page markers. Long documents are cut: every page keeps its start."""
    limit = limit or config.AI_MAX_CHARS
    blocks = [(f"[page {p['page']}]\n" if p["page"] else "", p["text"]) for p in pages]
    if sum(len(h) + len(t) for h, t in blocks) <= limit:
        return "\n".join(h + t for h, t in blocks), False
    share = max(limit // len(blocks), 300)
    return "\n".join(h + t[:share] for h, t in blocks)[:limit], True


def classify_document(text: str) -> ClassificationAnswer:
    instruction = (
        "Decide the document type from the body of the document. A heading or title can be wrong, and a document "
        "can mention other documents. Choose Unknown if unsure.\n"
        f"Types: {'; '.join(TYPES)}\n"
        "topic: what the document is about, under 12 words.\n"
        "evidence: up to 3 short phrases copied exactly from the document that show the type.")
    return ask(instruction, text, ClassificationAnswer, 500)

"""Stage A: what kind of document is it?"""
from backend import config
from backend.ai.llm import ask
from backend.ai.taxonomy import prompt_catalog
from backend.validation.schema_validator import ClassificationAnswer


def excerpt(pages: list, limit: int = 0) -> tuple[str, bool]:
    """Text with page markers. Long documents are cut: every page keeps its start."""
    limit = limit or config.AI_MAX_CHARS
    blocks = [(f"[page {p['page']}]\n" if p["page"] else "", p["text"]) for p in pages]
    if sum(len(h) + len(t) for h, t in blocks) <= limit:
        return "\n".join(h + t for h, t in blocks), False
    share = max(limit // len(blocks), 300)
    return "\n".join(h + t[:share] for h, t in blocks)[:limit], True


TYPE_TEXT = (
    "Name the document with a group and a type. document_group: exactly one group name from the list below "
    "(Unknown if you cannot tell). document_type: the type inside that group, spelled exactly as in the list. "
    "Only when no listed type fits, write a new short type name (2 to 5 words, no brackets) and still give "
    "the closest group. Decide from the body of the document: a heading or title can be wrong, and a "
    "document can mention other documents.\n"
    f"Groups and types:\n{prompt_catalog()}\n")


def classify_document(text: str, provider: str | None = None) -> ClassificationAnswer:
    instruction = (
        TYPE_TEXT +
        "topic: what the document is about, under 12 words.\n"
        "evidence: up to 3 short phrases copied exactly from the document that show the type.")
    return ask(instruction, text, ClassificationAnswer, 600, provider=provider)

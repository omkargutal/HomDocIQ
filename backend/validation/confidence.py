"""Check AI output against the source text. The model's own confidence is never enough."""
import re


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def pages_containing(value: str, pages: list) -> list:
    needle = squash(value)
    if len(needle) < 2:
        return []
    return [p["page"] for p in pages if needle in squash(p["text"])]


def verify_fields(fields: dict, pages: list):
    """Keep only values written in the document. Page numbers come from code, not the model."""
    kept, refs, dropped = {}, {}, []
    whole = squash("".join(p["text"] for p in pages))
    for name, value in fields.items():
        value = (value or "").strip()
        if not value:
            continue
        if len(squash(value)) >= 2 and squash(value) in whole:
            kept[name] = value
            refs[name] = [n for n in pages_containing(value, pages) if n][:5]
        else:
            dropped.append(name)
    return kept, refs, dropped


def unsupported_numbers(summary: str, text: str) -> list:
    have = squash(text)
    return [n for n in re.findall(r"\d[\d,./-]*\d|\d{2,}", summary) if squash(n) not in have]


def decide(ai_type: str, ai_confidence: str, evidence_found: int, rule_type, rule_firm: bool, rule_reason: str,
           ai_known: bool = True):
    """Return (document name, confidence, needs review, reason). Names are "Group (Type)".
    ai_known: the AI's type is in the classification list (a new type it made up goes to a person)."""
    if rule_firm:
        if ai_type == rule_type:
            return rule_type, "High", False, "Rules and AI agree"
        return rule_type, "Low", True, f"Rules say {rule_type}; AI says {ai_type}"
    if "Heading says" in rule_reason:
        return rule_type, "Low", True, rule_reason
    if ai_type == "Unknown":
        return rule_type, "Low", True, "AI could not decide"
    if not evidence_found:
        return ai_type, "Low", True, "AI evidence was not found in the document"
    if ai_type.startswith("Other (") or ai_confidence == "Low":
        return ai_type, "Low", True, "AI is not sure of the type"
    if rule_type and rule_type != ai_type:
        return ai_type, "Low", True, f"Top-of-page wording suggests {rule_type}"
    if not ai_known:
        return ai_type, "Medium", True, "New type, not in the classification list yet: check it and add it to the list"
    return ai_type, "Medium", False, "AI answer with evidence found in the document"

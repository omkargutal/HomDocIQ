"""Rule-based document type. The content decides; names and headings are never proof.

The rules live in the classification list (backend/ai/taxonomy.json), one rule per type, and give the
name as "Group (Type)". Rules that look at the whole text and find at least 2 markers give a firm answer.
Rules that only look at the top of page one are suggestions and go to a person (Needs Review).
Paired forms (Loan Estimate and Closing Disclosure) name each other, so their body wording decides.
"""
import re
from dataclasses import dataclass

from backend.ai.taxonomy import ENTRIES, PAIRED, Entry

HEAD = 1200            # characters at the top of page one that "head" rules read


def _order(e: Entry):
    return (e.rule.get("late", 0), e.index)


# Whole-text rules first, so a heading never outranks the body; then the top-of-page suggestions.
# Specific types come before general ones ("late" in the list moves a general rule to the end).
ALL_RULES = sorted((e for e in ENTRIES if e.rule and e.rule["where"] == "all"), key=_order)
HEAD_RULES = sorted((e for e in ENTRIES if e.rule and e.rule["where"] == "head"), key=_order)


def hits(patterns, s):
    return sum(bool(re.search(p, s)) for p in patterns)


@dataclass
class Result:
    doc_type: str | None          # "Group (Type)"
    firm: bool
    reason: str


def _heading_conflict(raw: str, entry: Entry) -> str | None:
    other = BY_LABEL_BY_TYPE[entry.rule["paired_with"]].rule["heading"]
    first = [" ".join(l.lower().split()) for l in raw.splitlines() if l.strip()][:2]
    if any(l == other or l.startswith(other + " (") for l in first):
        return f"Heading says '{other.title()}' but the content is {entry.label}"
    return None


BY_LABEL_BY_TYPE = {e.type: e for e in ENTRIES}


def _matches(e: Entry, text: str, n: int) -> bool:
    rule = e.rule
    if n < rule["min_hits"]:
        return False
    if rule.get("require") and not hits(rule["require"], text):
        return False
    if rule.get("exclude") and hits(rule["exclude"], text):
        return False
    return True


def classify(raw: str) -> Result:
    t = re.sub(r"\s+", " ", raw.lower())
    counts = {e.type: hits(e.rule["patterns"], t) for e in PAIRED}
    for e in PAIRED:
        mine, theirs = counts[e.type], counts[e.rule["paired_with"]]
        if mine >= e.rule["min_hits"] and mine > theirs:
            conflict = _heading_conflict(raw, e)
            return Result(e.label, not conflict, conflict or f"{mine} body markers")
    for firm, rules, text in ((True, ALL_RULES, t), (False, HEAD_RULES, t[:HEAD])):
        for e in rules:
            n = hits(e.rule["patterns"], text)
            if _matches(e, text, n) and (not firm or n >= 2):
                return Result(e.label, firm, f"{n} body markers" if firm else "Only top-of-page wording matched")
    return Result(None, False, "No rule matched")

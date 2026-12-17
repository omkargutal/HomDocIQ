"""The document classification list: groups, types and the rules that find them.

The list lives in backend/ai/taxonomy.json (or the file named in TAXONOMY_FILE in .env). Edit that file to
add a group, a type or a rule; this module checks it every time the app starts and stops with a clear
message if something is wrong, so a typing mistake can never silently change a document name.

Every document gets one name in the report: "Group (Type)", for example "Loan documents (Note)" or
"Securitization documents (Prospectus Supplement)". Group names never change. The type in brackets comes
from the list first. If the AI meets a document that is not in the list it may suggest a new type: it is
kept (under the closest group), marked as new, and written to data/new_document_types.jsonl so a person
can add it to the list later.

  python -m backend.ai.taxonomy check     check the list and print its size
  python -m backend.ai.taxonomy list      print every group and type
  python -m backend.ai.taxonomy new       types the AI suggested that are not in the list yet
"""
import difflib
import json
import os
import re
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend import config

FILE = Path(os.getenv("TAXONOMY_FILE") or Path(__file__).with_name("taxonomy.json"))
LABEL_MAX = 80                    # documents.doc_type is a 80-character column
OTHER, UNKNOWN = "Other", "Unknown"
UNCLASSIFIED = "Unclassified (Needs review)"
WHERES = ("all", "head", "paired")
NEW_TYPES_FILE = config.DATA / "new_document_types.jsonl"
_write_lock = threading.Lock()


class TaxonomyError(Exception):
    """The classification list has a mistake; the message lists every problem found."""


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def label(group: str, doc_type: str) -> str:
    return f"{group} ({doc_type})"


def validate(data) -> list[str]:
    """Every mistake in a classification list, as plain sentences (empty list = the list is fine)."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["The file must contain one JSON object with 'groups' and 'types'."]
    groups, types = data.get("groups"), data.get("types")
    if not isinstance(groups, list) or not groups or not all(isinstance(g, str) and g.strip() for g in groups):
        return ["'groups' must be a list of group names."]
    if not isinstance(types, list) or not types:
        return ["'types' must be a list."]
    seen_groups = set()
    for g in groups:
        if norm(g) in seen_groups:
            errors.append(f"Group '{g}' is listed twice.")
        seen_groups.add(norm(g))
        if re.search(r"[()\[\]]", g):
            errors.append(f"Group '{g}' must not contain brackets.")
    if OTHER not in groups:
        errors.append(f"The group '{OTHER}' is required (for documents that fit no group).")
    names: dict[str, str] = {}
    by_type: dict[str, dict] = {}
    for i, t in enumerate(types, start=1):
        where = f"Type #{i}"
        if not isinstance(t, dict) or not isinstance(t.get("type"), str) or not t["type"].strip():
            errors.append(f"{where}: needs a 'type' name.")
            continue
        name, group = t["type"].strip(), t.get("group")
        where = f"Type '{name}'"
        if group not in groups:
            errors.append(f"{where}: group '{group}' is not in 'groups'.")
            continue
        if re.search(r"[()\[\]]", name):
            errors.append(f"{where}: the main name must not contain brackets (put that wording in 'aliases').")
        if len(label(group, name)) > LABEL_MAX:
            errors.append(f"{where}: '{label(group, name)}' is longer than {LABEL_MAX} characters.")
        aliases = t.get("aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
            errors.append(f"{where}: 'aliases' must be a list of names.")
            aliases = []
        for n in [name, *aliases]:
            if not norm(n):
                errors.append(f"{where}: an empty name or alias.")
            elif norm(n) in names and names[norm(n)] != f"{group}|{name}":
                errors.append(f"{where}: the name '{n}' is already used by {names[norm(n)].replace('|', ' / ')}.")
            names[norm(n)] = f"{group}|{name}"
        if name in by_type:
            errors.append(f"{where}: the type name is listed twice.")
        by_type[name] = t
        if "rule" in t:
            errors += _validate_rule(where, t["rule"])
    for name, t in by_type.items():
        rule = t.get("rule") or {}
        if rule.get("where") == "paired":
            other = by_type.get(rule.get("paired_with"))
            if not other or (other.get("rule") or {}).get("where") != "paired" or other["rule"].get("paired_with") != name:
                errors.append(f"Type '{name}': 'paired_with' must name a type that is paired back with it.")
    return errors


def _validate_rule(where: str, rule) -> list[str]:
    errors = []
    if not isinstance(rule, dict):
        return [f"{where}: 'rule' must be an object."]
    if rule.get("where") not in WHERES:
        errors.append(f"{where}: rule 'where' must be one of {', '.join(WHERES)}.")
    pats = rule.get("patterns")
    if not isinstance(pats, list) or not pats or not all(isinstance(p, str) for p in pats):
        return errors + [f"{where}: rule needs a list of 'patterns'."]
    need = rule.get("min_hits")
    if not isinstance(need, int) or isinstance(need, bool) or not 1 <= need <= len(pats):
        errors.append(f"{where}: 'min_hits' must be a whole number from 1 to {len(pats)} (the number of patterns).")
    for key in ("patterns", "require", "exclude"):
        for p in rule.get(key, []) or []:
            try:
                re.compile(p)
            except re.error as exc:
                errors.append(f"{where}: bad pattern in '{key}': {p!r} ({exc}).")
    if not isinstance(rule.get("sample"), str) or not rule["sample"].strip():
        errors.append(f"{where}: rule needs a 'sample' text (the tests check that it finds this type).")
    if rule.get("where") == "paired" and not (rule.get("paired_with") and rule.get("heading")):
        errors.append(f"{where}: a paired rule needs 'paired_with' and 'heading'.")
    if "late" in rule and (not isinstance(rule["late"], int) or isinstance(rule["late"], bool)):
        errors.append(f"{where}: 'late' must be a whole number.")
    return errors


@dataclass(frozen=True)
class Entry:
    group: str
    type: str
    aliases: tuple
    rule: dict | None
    index: int

    @property
    def label(self) -> str:
        return label(self.group, self.type)


@dataclass(frozen=True)
class Resolved:
    """A document name. known = it is in the list. unknown = the document could not be classified."""
    group: str
    type: str
    label: str
    known: bool
    unknown: bool = False
    note: str = ""


def load(path: Path = FILE):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise TaxonomyError(f"The classification list {path} was not found.") from None
    except json.JSONDecodeError as exc:
        raise TaxonomyError(f"The classification list {path} is not valid JSON: {exc}") from None
    errors = validate(data)
    if errors:
        raise TaxonomyError(f"The classification list {path} has {len(errors)} problem(s):\n- " + "\n- ".join(errors))
    entries = [Entry(t["group"], t["type"].strip(), tuple(t.get("aliases", [])), t.get("rule"), i)
               for i, t in enumerate(data["types"])]
    return list(data["groups"]), entries


GROUPS, ENTRIES = load()
LOOKUP: dict[str, Entry] = {}
for _e in ENTRIES:
    for _n in (_e.type, *_e.aliases, _e.label):
        LOOKUP.setdefault(norm(_n), _e)
GROUP_KEYS = {}
for _g in GROUPS:
    GROUP_KEYS[norm(_g)] = _g
    GROUP_KEYS.setdefault(norm(_g).rstrip("s"), _g)        # "Loan document" = "Loan documents"
BY_LABEL = {e.label: e for e in ENTRIES}
PAIRED = [e for e in ENTRIES if e.rule and e.rule["where"] == "paired"]
GROUP_CHOICES = tuple(GROUPS) + (UNKNOWN,)                  # what the AI may answer as the group


def match_group(text: str | None) -> str | None:
    key = norm(text)
    if not key:
        return None
    if key in GROUP_KEYS or key.rstrip("s") in GROUP_KEYS:
        return GROUP_KEYS.get(key) or GROUP_KEYS[key.rstrip("s")]
    if key == norm(UNKNOWN):
        return UNKNOWN
    close = difflib.get_close_matches(key, list(GROUP_KEYS), n=1, cutoff=0.88)
    return GROUP_KEYS[close[0]] if close else None


def _parse_bracket(text: str) -> tuple[str, str] | None:
    """'Group (Type)' -> ('Group', 'Type') when the part before the bracket is a real group."""
    text = text.strip()
    if text.endswith(")") and " (" in text:
        head, _, tail = text.partition(" (")
        if (g := match_group(head)) and g != UNKNOWN:
            return g, tail[:-1].strip()
    return None


def split_answer(group: str | None, doc_type: str | None) -> tuple[str, str]:
    """Group and type as the AI may give them (also an old-style name or 'Group (Type)') -> (group, type)."""
    group, doc_type = (group or "").strip(), (doc_type or "").strip()
    g = match_group(group)
    if g and g != UNKNOWN and doc_type:
        return g, doc_type
    if doc_type:
        if (e := LOOKUP.get(norm(doc_type))):
            return e.group, e.type
        if (parsed := _parse_bracket(doc_type)):
            return parsed
        if norm(doc_type) in ("other", "unknown", "n a", "none", "unspecified"):
            return (UNKNOWN if norm(doc_type) != "other" else OTHER), ""
        return (g if g and g != UNKNOWN else OTHER), doc_type
    return (g or (UNKNOWN if not group else OTHER)), ""


def clean_new_type(text: str, group: str) -> str:
    """A type the AI made up: plain words only, no brackets, short enough to fit the label."""
    text = re.sub(r"[()\[\]{}\"]", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip(" .,;:-/")
    if text and text == text.lower():
        text = text.title()
    room = LABEL_MAX - len(group) - 3
    if len(text) > room:
        text = text[:room].rsplit(" ", 1)[0] or text[:room]
    return text


def resolve(group: str | None, doc_type: str | None) -> Resolved:
    """The one correct name for an answer: the list's own spelling and group when the type is in the
    list, otherwise a cleaned new type under the closest group."""
    g, t = split_answer(group, doc_type)
    if g == UNKNOWN and not t:
        return Resolved(UNKNOWN, "", UNKNOWN, False, True, "Could not be classified")
    if g == OTHER and not t:
        return Resolved(OTHER, "Unspecified", label(OTHER, "Unspecified"), False, False, "No type given")
    if not t:
        return Resolved(g, "Other", label(g, "Other"), False, False, f"No type given inside {g}")
    entry = LOOKUP.get(norm(t))
    if entry is None and (close := difflib.get_close_matches(norm(t), list(LOOKUP), n=1, cutoff=0.9)):
        entry = LOOKUP[close[0]]
    if entry is not None:
        note = f"'{t}' belongs to {entry.group}, not {g}" if g not in (entry.group, UNKNOWN, OTHER) else ""
        return Resolved(entry.group, entry.type, entry.label, True, False, note)
    group = g if g not in (UNKNOWN,) else OTHER
    new = clean_new_type(t, group) or "Unspecified"
    return Resolved(group, new, label(group, new), False, False, f"'{new}' is not in the list")


def display_label(stored: str | None) -> str:
    """The name for the Excel report, also for documents classified before this list existed."""
    if not stored or norm(stored) in ("unknown", "none"):
        return UNCLASSIFIED
    if (e := LOOKUP.get(norm(stored))):
        return e.label
    if (parsed := _parse_bracket(stored)):
        return resolve(*parsed).label
    return resolve(OTHER, stored).label


def prompt_catalog() -> str:
    """The list as the AI reads it: one line per group, type names only."""
    lines = []
    for g in GROUPS:
        names = [e.type for e in ENTRIES if e.group == g]
        if g == OTHER:
            lines.append(f"{g}: anything that fits no other group")
        else:
            lines.append(f"{g}: " + "; ".join(names))
    return "\n".join(lines)


def record_new_type(res: Resolved, topic: str = "") -> None:
    """Remember a type the AI suggested that is not in the list (one line per document)."""
    row = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "group": res.group,
           "type": res.type, "topic": (topic or "")[:200]}
    try:
        with _write_lock, NEW_TYPES_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass                                    # a full disk must not stop the classification


def new_types() -> list[tuple[str, str, int]]:
    """(group, type, how many documents) for the suggestions so far, most often first."""
    counts: dict[tuple[str, str], int] = {}
    if NEW_TYPES_FILE.is_file():
        for line in NEW_TYPES_FILE.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            counts[(row["group"], row["type"])] = counts.get((row["group"], row["type"]), 0) + 1
    return sorted(((g, t, n) for (g, t), n in counts.items()), key=lambda x: -x[2])


def _main(argv: list[str]) -> int:
    command = argv[0] if argv else "check"
    if command == "check":
        rules = sum(1 for e in ENTRIES if e.rule)
        print(f"OK: {len(GROUPS)} groups, {len(ENTRIES)} types, {rules} with rules. File: {FILE}")
    elif command == "list":
        for g in GROUPS:
            print(f"\n{g}")
            for e in (e for e in ENTRIES if e.group == g):
                print(f"  - {e.type}" + (f"   (also: {', '.join(e.aliases)})" if e.aliases else ""))
    elif command == "new":
        rows = new_types()
        print("\n".join(f"{n:4d}  {g} ({t})" for g, t, n in rows) if rows else "No new types suggested yet.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))

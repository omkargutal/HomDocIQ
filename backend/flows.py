"""Flows: a saved list of steps (nodes) that the worker runs, built in the dashboard's flow editor.

A flow is JSON:  {"nodes": [{"id": "n1", "type": "onedrive", "settings": {...}}, ...]}

The steps run in three stages, in this order:
  read    a source (OneDrive, ZIP or folder), Extract text, and optionally OCR and Convert old formats
  ai      Document type, then optionally Mortgage fields and Summary, then Checks
  report  the Excel report
validate() checks the order and the settings and turns a flow into a Plan the worker can run.
"""
import re
from dataclasses import dataclass, field

from backend import config

PROVIDERS = [{"value": "server", "label": "Company server"},
             {"value": "auto", "label": "Company server, local AI as backup"},
             {"value": "local", "label": "Local AI (Ollama)"}]

# Every step the editor offers. The dashboard draws its step list and settings panel from this.
CATALOG = {
    "onedrive": {"stage": "read", "group": "Sources", "kind": "Source", "title": "OneDrive",
                 "heading": "OneDrive Source", "abbr": "OD",
                 "help": "Reads ZIP archives or folders directly from OneDrive. Only the required file content "
                         "is fetched for processing.",
                 "details": {"title": "How it works",
                             "items": [
                                 "Reads files directly from your OneDrive account without downloading the entire ZIP.",
                                 "Processes every Nth file based on the sample interval.",
                                 "Stops after the specified number of selected files (if set).",
                                 "Includes files in nested folders and supports common formats (PDF, DOC, DOCX, TXT, etc.).",
                             ]},
                 "fields": [{"key": "path", "kind": "onedrive", "label": "OneDrive ZIP or folder",
                             "default": "onedrive:/", "placeholder": "onedrive:/Cases/2026.zip"},
                            {"key": "every", "kind": "number", "label": "Sample interval",
                             "sublabel": "(1 = every file)", "default": 1},
                            {"key": "limit", "kind": "number", "label": "Maximum files to process",
                             "sublabel": "(0 = no limit)", "default": 0}]},
    "zip": {"stage": "read", "group": "Sources", "kind": "Source", "title": "ZIP on this computer", "abbr": "ZP",
            "help": "Reads a ZIP file from the data/archives folder (or a folder listed in SOURCE_FOLDERS), "
                    "including ZIPs inside it.",
            "fields": [{"key": "path", "kind": "local", "label": "ZIP file", "default": ""},
                       {"key": "every", "kind": "number", "label": "Sample interval",
                        "sublabel": "(1 = every file)", "default": 1},
                       {"key": "limit", "kind": "number", "label": "Maximum files to process",
                        "sublabel": "(0 = no limit)", "default": 0}]},
    "folder": {"stage": "read", "group": "Sources", "kind": "Source", "title": "Folder on this computer", "abbr": "FD",
               "help": "Reads every file in a folder and its subfolders: one inside data/archives, or inside a "
                       "folder listed in SOURCE_FOLDERS, such as a OneDrive folder synced to this computer.",
               "fields": [{"key": "path", "kind": "local", "label": "Folder", "default": ""},
                          {"key": "every", "kind": "number", "label": "Sample interval",
                           "sublabel": "(1 = every file)", "default": 1},
                          {"key": "limit", "kind": "number", "label": "Maximum files to process",
                           "sublabel": "(0 = no limit)", "default": 0}]},
    "extract": {"stage": "read", "group": "Reading", "kind": "Read", "title": "Extract text", "abbr": "TX",
                "required": True,
                "help": "Reads PDF, Word, Excel, emails, web pages and text with Unstructured, then the fallback readers.",
                "fields": [{"key": "max_pages", "kind": "number", "label": "Pages read from long PDFs",
                            "default": config.MAX_PAGES, "note": "The first pages and the last page."},
                           {"key": "workers", "kind": "number", "label": "Files read at the same time",
                            "default": config.EXTRACT_WORKERS}]},
    "ocr": {"stage": "read", "group": "Reading", "kind": "Read", "title": "OCR scans and images", "abbr": "OC",
            "help": "Reads text from scans and pictures, in English. Without this step, images are marked "
                    "Failed and scanned PDFs have no text.",
            "fields": [{"key": "engine", "kind": "select", "label": "Engine", "default": "paddle",
                        "options": [{"value": "paddle", "label": "PaddleOCR"}, {"value": "tesseract", "label": "Tesseract"},
                                    {"value": "qwen", "label": "Qwen (company AI server)"}]},
                       {"key": "fallback", "kind": "toggle", "label": "Use Tesseract if PaddleOCR finds little",
                        "default": True}]},
    "convert": {"stage": "read", "group": "Reading", "kind": "Read", "title": "Convert old formats", "abbr": "LO",
                "help": "LibreOffice turns DOC, RTF, PowerPoint, OpenDocument, WordPerfect and similar files into "
                        "DOCX or PDF before reading. Without this step, those files are marked Failed.",
                "fields": [{"key": "retry_pdf", "kind": "toggle", "default": True,
                            "label": "Retry Word and Excel files as PDF when reading fails"}]},
    "classify": {"stage": "ai", "group": "AI", "kind": "AI", "title": "Document type", "abbr": "AI",
                 "help": "Asks the AI what kind of document each file is, and its topic.",
                 "fields": [{"key": "provider", "kind": "select", "label": "AI to use", "default": "server",
                             "options": PROVIDERS},
                            {"key": "max_chars", "kind": "number", "label": "Characters of text sent per document",
                             "default": config.AI_MAX_CHARS}]},
    "fields": {"stage": "ai", "group": "AI", "kind": "AI", "title": "Mortgage fields", "abbr": "MF",
               "help": "Copies mortgage details such as loan amount and borrower from the document.",
               "fields": [{"key": "provider", "kind": "select", "label": "AI to use", "default": "server",
                           "options": PROVIDERS}]},
    "summary": {"stage": "ai", "group": "AI", "kind": "AI", "title": "Summary", "abbr": "SM",
                "help": "Writes a summary of about 100 words for each document.",
                "fields": [{"key": "provider", "kind": "select", "label": "AI to use", "default": "server",
                            "options": PROVIDERS}]},
    "checks": {"stage": "ai", "group": "Checks", "kind": "Check", "title": "Checks and confidence", "abbr": "CK",
               "help": "Compares the rules with the AI, gives each row High, Medium or Low confidence and marks "
                       "doubtful rows Needs review. Needed whenever the AI runs.",
               "fields": [{"key": "strip_unfound", "kind": "toggle", "default": True,
                           "label": "Remove field values not found in the text"}]},
    "report": {"stage": "report", "group": "Output", "kind": "Output", "title": "Excel report", "abbr": "XL",
               "required": True,
               "help": "Writes one row per file: ID, file name, location link, classification, confidence, "
                       "summary and status.",
               "fields": [{"key": "file_name", "kind": "text", "label": "Report name", "default": "report.xlsx",
                           "note": "Saved in data/reports, with the run number added."}]},
}
SOURCES = ("onedrive", "zip", "folder")
STAGE_ORDER = {"read": 0, "ai": 1, "report": 2}
LIMITS = {"every": (1, 100000), "limit": (0, 10000000), "max_pages": (2, 500), "workers": (1, 8),
          "max_chars": (1000, 100000)}
REPORT_NAME = re.compile(r"^[\w .()-]{1,80}\.xlsx$")


class FlowError(Exception):
    pass


@dataclass
class Plan:
    source_type: str
    source_path: str
    every: int = 1
    limit: int = 0
    workers: int = config.EXTRACT_WORKERS
    extract: dict = field(default_factory=dict)   # options for extraction_router.extract
    ai: dict | None = None                         # options for pipeline.analyse_with_ai; None = no AI
    report_name: str = "report.xlsx"


def default_flow() -> dict:
    types = ["onedrive", "extract", "ocr", "convert", "classify", "summary", "checks", "report"]
    nodes = [{"id": f"n{i}", "type": t, "settings": defaults(t)} for i, t in enumerate(types, 1)]
    return {"nodes": nodes, "edges": chain_edges(nodes)}


def chain_edges(nodes: list) -> list:
    """Connections that join the steps one after another, in list order."""
    return [{"from": a["id"], "to": b["id"]} for a, b in zip(nodes, nodes[1:])]


LABEL_MAX = 60


def _connections(nodes: list, edges, add) -> list:
    """Check the connections and return the nodes in the order they are joined.

    A flow without "edges" (saved before connections existed) is joined in list order. Steps run one
    after another, so every step needs one connection in and one out, apart from the first and the last.
    """
    if edges is None:
        return nodes
    by_id = {n["id"]: n for n in nodes}
    title = lambda i: by_id[i].get("label") or CATALOG[by_id[i]["type"]]["title"]
    if not isinstance(edges, list):
        add("The connections could not be read")
        return nodes
    outs, ins = {}, {}
    for e in edges:
        a, b = (e.get("from"), e.get("to")) if isinstance(e, dict) else (None, None)
        if a not in by_id or b not in by_id:
            add("A connection points to a step that is not in the flow")
            continue
        if a == b:
            add(f"{title(a)} is connected to itself", a)
            continue
        if b in outs.setdefault(a, []):
            continue
        outs[a].append(b)
        ins.setdefault(b, []).append(a)
    for i, targets in outs.items():
        if len(targets) > 1:
            add(f"{title(i)} connects to more than one step; steps run one after another", i)
    for i, sources in ins.items():
        if len(sources) > 1:
            add(f"{title(i)} has more than one step connected into it", i)
    starts = [n["id"] for n in nodes if n["id"] not in ins]
    ends = [n["id"] for n in nodes if n["id"] not in outs]
    if len(nodes) > 1:
        for i in starts[1:]:
            add(f"{title(i)} is not connected to the step before it", i)
        for i in ends[:-1]:
            add(f"{title(i)} is not connected to the step after it", i)
    # Follow the chain from the first start; anything not reached is unconnected or in a loop.
    order, seen, at = [], set(), starts[0] if starts else None
    while at is not None and at not in seen:
        seen.add(at)
        order.append(by_id[at])
        nxt = outs.get(at, [])
        at = nxt[0] if len(nxt) == 1 else None
    if not starts:
        add("The connections go round in a loop")
    elif len(order) < len(nodes) and len(starts) == 1 and len(ends) <= 1:
        add("The connections go round in a loop")
    return order if len(order) == len(nodes) else nodes


def defaults(node_type: str) -> dict:
    return {f["key"]: f["default"] for f in CATALOG[node_type]["fields"]}


def _settings(node: dict, add) -> dict:
    spec = CATALOG[node["type"]]
    given = node.get("settings") or {}
    out = {}
    for f in spec["fields"]:
        value = given.get(f["key"], f["default"])
        where = f"{spec['title']}: {f['label']}"
        if f["kind"] == "number":
            try:
                value = int(value)
            except (TypeError, ValueError):
                add(f"{where} must be a whole number", node["id"])
                continue
            low, high = LIMITS[f["key"]]
            if not low <= value <= high:
                add(f"{where} must be between {low} and {high}", node["id"])
        elif f["kind"] == "toggle":
            value = bool(value)
        elif f["kind"] == "select":
            if value not in {o["value"] for o in f["options"]}:
                add(f"{where}: choose one of the options", node["id"])
        else:
            value = str(value or "").strip()
        out[f["key"]] = value
    return out


def validate(flow: dict) -> tuple[list[str], Plan | None]:
    """(errors, plan). The plan is None when there are errors."""
    problems, plan = check(flow)
    return [p["message"] for p in problems], plan


def check(flow: dict) -> tuple[list[dict], Plan | None]:
    """(problems, plan). Each problem is {"message", "node": the step it is about or None,
    "add": a step type that would fix it or None}. The plan is None when there are problems."""
    problems: list[dict] = []

    def add(message: str, node: str | None = None, fix: str | None = None):
        if not any(p["message"] == message for p in problems):
            problems.append({"message": message, "node": node, "add": fix})

    nodes = flow.get("nodes") if isinstance(flow, dict) else None
    if not isinstance(nodes, list) or not nodes:
        return [{"message": "The flow has no steps", "node": None, "add": None}], None
    if len(nodes) > 30:
        return [{"message": "The flow has too many steps", "node": None, "add": None}], None
    ids, nodes = set(), [dict(n) if isinstance(n, dict) else n for n in nodes]
    for i, node in enumerate(nodes):
        t = node.get("type") if isinstance(node, dict) else None
        if t not in CATALOG:
            return [{"message": f"Unknown step: {str(t)[:40]}", "node": None, "add": None}], None
        if not isinstance(node.get("id"), str) or not node["id"] or node["id"] in ids:
            node["id"] = f"step{i + 1}"     # old or hand-made flows: give every step its own id
        ids.add(node["id"])
        label = node.get("label")
        if label is not None and (not isinstance(label, str) or len(label) > LABEL_MAX):
            add(f"{CATALOG[t]['title']}: the step name must be at most {LABEL_MAX} characters", node["id"])

    nodes = _connections(nodes, flow.get("edges"), add)
    first_of = {}
    for node in nodes:
        if node["type"] in first_of:
            add(f"{CATALOG[node['type']]['title']} is in the flow twice", node["id"])
        first_of.setdefault(node["type"], node["id"])
    types = [n["type"] for n in nodes]
    seen = set(types)

    sources = [n for n in nodes if n["type"] in SOURCES]
    if not sources:
        add("The flow needs a source (OneDrive, ZIP or folder)", fix="onedrive")
    elif len(sources) > 1:
        add("The flow needs exactly one source (OneDrive, ZIP or folder)", sources[1]["id"])
    elif types[0] not in SOURCES:
        add("The source must be the first step", sources[0]["id"])
    for t, spec in CATALOG.items():
        if spec.get("required") and t not in seen:
            add(f"The flow needs the {spec['title']} step", fix=t)
    if "report" in seen and types[-1] != "report":
        add("Excel report must be the last step", first_of["report"])
    stages = [STAGE_ORDER[CATALOG[t]["stage"]] for t in types]
    for i in range(1, len(stages)):
        if stages[i] < stages[i - 1]:
            add("Reading steps must come before AI steps, and AI steps before the report", nodes[i]["id"])
            break
    if seen & {"fields", "summary", "checks"} and "classify" not in seen:
        add("Mortgage fields, Summary and Checks need the Document type step", fix="classify")
    if "classify" in seen and "checks" not in seen:
        add("The AI steps need the Checks step after them", fix="checks")
    if "checks" in seen and types.index("checks") != max(i for i, t in enumerate(types) if CATALOG[t]["stage"] == "ai"):
        add("Checks must be the last AI step", first_of["checks"])

    settings = {}
    for n in nodes:
        settings.setdefault(n["type"], _settings(n, add))
    if len(sources) == 1:
        src_type = sources[0]["type"]
        path = str(settings[src_type].get("path", ""))
        if src_type == "onedrive":
            if not path.startswith("onedrive:/") or path.rstrip("/") == "onedrive:":
                add("OneDrive: give a ZIP or folder, for example onedrive:/Cases/2026.zip", sources[0]["id"])
        elif not path:
            add(f"{CATALOG[src_type]['title']}: choose a ZIP or folder", sources[0]["id"])
    if "report" in settings and not REPORT_NAME.match(str(settings["report"].get("file_name", ""))):
        add("Excel report: the name must end in .xlsx and use only letters, numbers, spaces, - _ ( ) .", first_of["report"])
    if problems:
        return problems, None
    src = settings[src_type]

    ocr = settings.get("ocr")
    convert = settings.get("convert")
    plan = Plan(source_type=src_type, source_path=src["path"], every=src["every"], limit=src["limit"],
                workers=settings["extract"]["workers"], report_name=settings["report"]["file_name"],
                extract={"max_pages": settings["extract"]["max_pages"],
                         "ocr": ocr is not None,
                         "ocr_engine": ocr["engine"] if ocr else "paddle",
                         "ocr_fallback": ocr["fallback"] if ocr else False,
                         "convert": convert is not None,
                         "retry_pdf": bool(convert and convert["retry_pdf"])})
    if "classify" in seen:
        plan.ai = {"provider": settings["classify"]["provider"],
                   "max_chars": settings["classify"]["max_chars"],
                   "fields": settings["fields"]["provider"] if "fields" in seen else None,
                   "summary": settings["summary"]["provider"] if "summary" in seen else None,
                   "strip_unfound": settings["checks"]["strip_unfound"]}
    return [], plan

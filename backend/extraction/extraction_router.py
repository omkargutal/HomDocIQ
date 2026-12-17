"""One normalised result for every format: pages of text, tables, metadata and method."""
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from backend import config
from backend.archive.file_detector import detect, extension
from backend.extraction import fallback_readers as fallback
from backend.extraction.legacy_converter import convert
from backend.extraction.ocr_engine import ocr_image, ocr_pdf
from backend.extraction.unstructured_engine import partition_native

TEXT_KINDS = {"pdf", "docx", "xlsx", "xls", "msg", "eml", "htm", "html", "txt", "csv"}
CONVERT = {"doc": "docx", "rtf": "docx"}
IMAGE_KINDS = {"png", "jpg", "jpeg", "tiff", "tif", "bmp", "gif", "webp"}
WEB_ARCHIVES = {"mht", "mhtml"}

# What a flow can switch on or off (see backend/flows.py). The defaults read everything.
DEFAULT_OPTIONS = {"max_pages": None, "ocr": True, "ocr_engine": None, "ocr_fallback": True,
                   "convert": True, "retry_pdf": True}


@dataclass
class Extraction:
    extension: str
    detected_type: str
    method: str = ""
    status: str = "ok"                  # ok | no_text | unsupported | failed
    error: str | None = None
    total_pages: int | None = None
    pages: list = field(default_factory=list)   # [{"page": 1 or None, "text": ...}]
    tables: list = field(default_factory=list)  # [{"page": ..., "text": ...}]
    metadata: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(p["text"] for p in self.pages)

    def to_dict(self) -> dict:
        return asdict(self)


def is_readable(text: str) -> bool:
    return len(re.sub(r"\W", "", text)) >= 100


def _collect(result: Extraction, elements, page_numbers=None):
    pages: dict = {}
    for element in elements:
        number = element.metadata.page_number
        if number and page_numbers:
            number = page_numbers[number - 1]
        pages.setdefault(number, []).append(str(element))
        if element.category == "Table":
            result.tables.append({"page": number, "text": str(element)})
    result.pages = [{"page": n, "text": "\n".join(lines)} for n, lines in pages.items()]


def _trim_pdf(path: Path, result: Extraction, opts: dict):
    """Long PDFs: keep the first pages and the last, remembering the real page numbers."""
    from pypdf import PdfReader, PdfWriter

    max_pages = opts["max_pages"] or config.MAX_PAGES
    reader = PdfReader(path)
    result.total_pages = len(reader.pages)
    for key, value in (reader.metadata or {}).items():
        result.metadata[str(key).lstrip("/")] = str(value)[:200]
    if result.total_pages <= max_pages:
        return path, None
    numbers = list(range(1, max_pages)) + [result.total_pages]
    writer = PdfWriter()
    for n in numbers:
        writer.add_page(reader.pages[n - 1])
    short = path.with_name("short.pdf")
    writer.write(short)
    result.metadata["pages_read"] = f"1-{max_pages - 1} and {result.total_pages}"
    return short, numbers


def _read_pdf(source: Path, result: Extraction, opts: dict, numbers=None):
    """Native text first; OCR (PaddleOCR, then Tesseract) when the PDF is a scan and OCR is on."""
    _collect(result, partition_native(source, "pdf"), numbers)
    if not is_readable(result.text) and opts["ocr"]:
        elements, method, score = ocr_pdf(source, opts["ocr_engine"], opts["ocr_fallback"])
        result.method, result.tables = f"{result.method}+{method}" if "+" in result.method else method, []
        if score is not None:
            result.metadata["ocr_confidence"] = score
        _collect(result, elements, numbers)


def _primary(path: Path, kind: str, result: Extraction, opts: dict):
    """Reader chain. Unstructured first, fallback readers for what it cannot read."""
    if kind in IMAGE_KINDS:
        elements, result.method, score = ocr_image(path, opts["ocr_engine"], opts["ocr_fallback"],
                                                   opts["max_pages"] or 0)
        if score is not None:
            result.metadata["ocr_confidence"] = score
        _collect(result, elements)
    elif kind in CONVERT:
        result.method = "libreoffice+unstructured"
        _collect(result, partition_native(convert(path, CONVERT[kind]), CONVERT[kind]))
    elif kind == "pdf":
        source, numbers = _trim_pdf(path, result, opts)
        result.method = "unstructured"
        _read_pdf(source, result, opts, numbers)
    elif kind in WEB_ARCHIVES:
        page = fallback.mht_to_html(path)
        result.method = "mht+unstructured"
        _collect(result, partition_native(page, "html" if page.suffix == ".html" else "txt"))
    elif kind in fallback.LIBREOFFICE_TO_PDF:
        pdf = fallback.to_pdf(path)
        source, numbers = _trim_pdf(pdf, result, opts)
        result.method = "libreoffice-pdf+unstructured"
        _read_pdf(source, result, opts, numbers)
    elif kind in TEXT_KINDS:
        result.method = "unstructured"
        _collect(result, partition_native(path, kind))
    else:                                   # unknown kind that looks like plain text
        result.method = "plain-text"
        _collect(result, partition_native(path, "txt"))


def _second_try(path: Path, kind: str, result: Extraction, opts: dict) -> bool:
    """When the first reader fails or finds no text: LibreOffice to PDF for documents, tag
    stripping for web pages. Returns True if a fallback was tried."""
    result.tables = []
    if kind in ("docx", "xlsx", "xls", "doc", "rtf") and opts["convert"] and opts["retry_pdf"]:
        pdf = fallback.to_pdf(path)
        source, numbers = _trim_pdf(pdf, result, opts)
        result.method = "fallback:libreoffice-pdf"
        _read_pdf(source, result, opts, numbers)
        return True
    if kind in ("htm", "html"):
        result.method = "fallback:plain-text"
        _collect(result, partition_native(fallback.strip_html(path), "txt"))
        return True
    return False


def extract(name: str, data: bytes, options: dict | None = None) -> Extraction:
    """options: what the flow switched on (DEFAULT_OPTIONS keys); None reads with every reader."""
    opts = {**DEFAULT_OPTIONS, **(options or {})}
    result = Extraction(extension(name), detect(name, data))
    kind = result.detected_type
    known = TEXT_KINDS | IMAGE_KINDS | set(CONVERT) | WEB_ARCHIVES | fallback.LIBREOFFICE_TO_PDF
    if kind not in known and not fallback.looks_like_text(data):
        result.status, result.error = "unsupported", f"No reader for .{kind[:10] or 'unknown'} files"
        return result
    if kind in IMAGE_KINDS and not opts["ocr"]:
        result.status, result.error = "unsupported", "Pictures need the OCR step, which is not in this flow"
        return result
    if (kind in CONVERT or kind in fallback.LIBREOFFICE_TO_PDF) and not opts["convert"]:
        result.status, result.error = "unsupported", "This format needs the Convert old formats step, which is not in this flow"
        return result
    with tempfile.TemporaryDirectory(dir=config.DATA / "temp") as folder:
        path = Path(folder) / f"file.{kind if kind in known else 'txt'}"
        path.write_bytes(data)
        error = None
        try:
            _primary(path, kind, result, opts)
        except Exception as exc:
            error = f"Could not read: {type(exc).__name__}"
        if error or not is_readable(result.text):
            try:
                if _second_try(path, kind, result, opts):
                    error = None
            except Exception:
                pass
        if error and not is_readable(result.text):
            result.status, result.error = "failed", error
            return result
    if not is_readable(result.text):
        result.status, result.error = "no_text", ("Too little readable text, even after OCR where possible"
                                                  if opts["ocr"] else "Too little readable text; the OCR step is not in this flow")
    return result

"""Readers for files Unstructured cannot read directly. All run on this Mac."""
import email
import re
from email import policy
from pathlib import Path

from backend.extraction.legacy_converter import convert

# Office and other formats LibreOffice can turn into PDF; the PDF is then read normally.
LIBREOFFICE_TO_PDF = {"ppt", "pptx", "pps", "ppsx", "odt", "ods", "odp", "odg", "wpd", "wps", "wks",
                      "pub", "vsd", "vsdx", "sxw", "dot", "dotx", "xlsb", "xlsm", "docm", "numbers"}
TEXT_LIKE = {"xml", "json", "md", "log", "ics", "vcf", "ini", "yaml", "yml", "tsv", "eml~"}


def mht_to_html(path: Path) -> Path:
    """A saved web archive (.mht/.mhtml) is an email-style bundle: keep its page (HTML or text)."""
    message = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    parts = list(message.walk()) if message.is_multipart() else [message]
    for wanted in ("text/html", "text/plain"):
        for part in parts:
            if part.get_content_type() == wanted:
                body = part.get_content()
                if isinstance(body, bytes):
                    body = body.decode(part.get_content_charset() or "utf-8", "replace")
                out = path.with_suffix(".html" if wanted == "text/html" else ".txt")
                out.write_text(body, encoding="utf-8")
                return out
    raise ValueError("No page inside the web archive")


def to_pdf(path: Path) -> Path:
    return convert(path, "pdf")


def looks_like_text(data: bytes) -> bool:
    """For unknown files: mostly printable characters and no zero bytes."""
    sample = data[:20000]
    if not sample or b"\x00" in sample:
        return False
    try:
        text = sample.decode("utf-8")
    except UnicodeDecodeError:
        text = sample.decode("latin-1")
    printable = len(re.findall(r"[\w\s.,;:!?$%/()\-'\"@#&*+=<>\[\]{}]", text))
    return printable / len(text) > 0.95


def strip_html(path: Path) -> Path:
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    out = path.with_name("stripped.txt")
    out.write_text(re.sub(r"[ \t]+", " ", text), encoding="utf-8")
    return out

"""Identify a file by its first bytes, so a wrong extension does not mislead us."""
import io
import zipfile

SIGNATURES = [(b"%PDF", "pdf"), (b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpg"),
              (b"II*\x00", "tiff"), (b"MM\x00*", "tiff"), (b"GIF8", "gif"), (b"BM", "bmp"),
              (b"{\\rtf", "rtf")]


def extension(name: str) -> str:
    base = name.rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def detect(name: str, data: bytes) -> str:
    ext = extension(name)
    for magic, kind in SIGNATURES:
        if data.startswith(magic):
            return kind
    if data.startswith(b"\xd0\xcf\x11\xe0"):           # old Office container
        return ext if ext in ("doc", "xls", "msg") else "doc"
    if data.startswith(b"PK\x03\x04"):
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            return ext
        for folder, kind in (("word/", "docx"), ("xl/", "xlsx"), ("ppt/", "pptx")):
            if any(n.startswith(folder) for n in names):
                return kind
    return ext

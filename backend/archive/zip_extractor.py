"""Walk a ZIP one entry at a time without unpacking the whole archive.

Entry names are only ever recorded, never used as paths on disk.
"""
import hashlib
import zipfile
from dataclasses import dataclass

from backend import config
from backend.archive.nested_zip import walk_nested


@dataclass
class Entry:
    path: str                 # "folder/file.pdf" or "inner.zip!/file.pdf"
    size: int
    data: bytes | None = None
    sha256: str | None = None
    skip: str | None = None   # reason this is not a document
    error: str | None = None  # reason it could not be read


def junk_reason(path: str, size: int) -> str | None:
    parts = path.replace("!/", "/").split("/")
    name = parts[-1]
    if "__MACOSX" in parts or name in (".DS_Store", "Thumbs.db", "desktop.ini") or name.startswith("~$"):
        return "System file"
    if any(p.endswith("_files") for p in parts[:-1]):
        return "Saved web page asset"
    if size == 0:
        return "Empty file"
    return None


def walk(source, prefix: str = "", depth: int = 0, done: frozenset = frozenset()):
    """Yield one Entry per file. Paths in `done` are not read again (resume)."""
    zf = source if isinstance(source, zipfile.ZipFile) else zipfile.ZipFile(source)
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            path = prefix + info.filename
            nested = info.filename.lower().endswith(".zip")
            if path in done and not nested:
                continue
            entry = Entry(path, info.file_size, skip=junk_reason(path, info.file_size))
            if entry.skip:
                if path not in done:
                    yield entry
                continue
            if info.flag_bits & 0x1:
                entry.error = "Password protected"
            elif nested:
                yield from walk_nested(zf, info, entry, depth, done)
                continue
            elif info.file_size > config.MAX_FILE_BYTES:
                entry.error = "File too large for this version"
            else:
                try:
                    entry.data = zf.read(info)
                    entry.sha256 = hashlib.sha256(entry.data).hexdigest()
                except NotImplementedError:
                    entry.error = "Unsupported ZIP compression (for example Deflate64)"
                except Exception as exc:
                    entry.error = f"Could not unpack: {type(exc).__name__}"
            yield entry

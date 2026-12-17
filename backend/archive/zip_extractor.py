"""Walk a ZIP one entry at a time without unpacking the whole archive.

Entry names are only ever recorded, never used as paths on disk.

Eager walk (default): each entry's bytes are read as it is yielded.
Lazy walk (opener given): entries come with `load` and no bytes yet, so the caller can skip the ones
it does not want (a pilot sample) and fetch the rest several at a time (see fill and the pipeline).
Each thread then reads through its own ZipFile from `opener`, because one ZipFile reads one entry at
a time, and for a OneDrive ZIP every read is a network request.
"""
import hashlib
import threading
import zipfile
from dataclasses import dataclass
from typing import Callable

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
    load: Callable[[], bytes] | None = None   # lazy walk: fetches the bytes; fill() calls it


class LoadError(Exception):
    """A reason, worded for the report, why a file's bytes could not be read."""


def fill(entry: Entry) -> Entry:
    """Read the bytes of an entry with `load`, and its sha256. Problems go to entry.error, except a
    lost OneDrive sign-in, which stops the run instead of marking every file failed."""
    from backend.archive.onedrive import OneDriveSignInError

    load, entry.load = entry.load, None
    if load is None or entry.skip or entry.error or entry.data is not None:
        return entry
    if entry.size > config.MAX_FILE_BYTES:
        entry.error = "File too large for this version"
        return entry
    try:
        entry.data = load()
        entry.sha256 = hashlib.sha256(entry.data).hexdigest()
    except OneDriveSignInError:
        raise
    except LoadError as exc:
        entry.error = str(exc)
    except Exception as exc:
        entry.error = f"Could not read: {type(exc).__name__}"
    return entry


class _PerThread:
    """One ZipFile per thread, opened on first use."""

    def __init__(self, opener):
        self._opener, self._local = opener, threading.local()

    def read(self, info) -> bytes:
        zf = getattr(self._local, "zf", None)
        if zf is None:
            zf = self._local.zf = self._opener()
        return zf.read(info)


def _zip_reader(read, info):
    def load() -> bytes:
        try:
            return read(info)
        except NotImplementedError:
            raise LoadError("Unsupported ZIP compression (for example Deflate64)") from None
        except LoadError:
            raise
        except Exception as exc:
            from backend.archive.onedrive import OneDriveSignInError
            if isinstance(exc, OneDriveSignInError):
                raise
            raise LoadError(f"Could not unpack: {type(exc).__name__}") from None
    return load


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


def walk(source, prefix: str = "", depth: int = 0, done: frozenset = frozenset(), opener=None):
    """Yield one Entry per file. Paths in `done` are not read again (resume).

    opener: makes another ZipFile of the same archive. Given, the walk is lazy (see the module text).
    Inner ZIPs are always walked eagerly: they are copied to a temporary file that only lives while
    the walk is inside them, and reading them from this disk is fast anyway."""
    zf = source if isinstance(source, zipfile.ZipFile) else zipfile.ZipFile(source)
    reader = _PerThread(opener) if opener else None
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
            else:
                entry.load = _zip_reader(reader.read if reader else zf.read, info)
                if not reader:
                    fill(entry)
            yield entry

"""Walk a normal (not zipped) folder, on this Mac or in OneDrive, one file at a time.

Yields the same Entry records as the ZIP walker, with paths relative to the chosen folder.
ZIP files found inside the folder are opened too ("case/old.zip!/file.pdf").
"""
import hashlib
import os
import zipfile
from pathlib import Path

from backend import config
from backend.archive import onedrive
from backend.archive.zip_extractor import Entry, junk_reason, walk


def walk_folder(root: Path, done: frozenset = frozenset()):
    """Local folder. Links (symlinks) are not followed, so nothing outside the folder is read."""
    root = Path(root)
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            file = Path(folder) / name
            if file.is_symlink():
                continue
            path = file.relative_to(root).as_posix()
            nested = name.lower().endswith(".zip")
            if path in done and not nested:
                continue
            try:
                size = file.stat().st_size
            except OSError as exc:
                yield Entry(path, 0, error=f"Could not open: {type(exc).__name__}")
                continue
            entry = Entry(path, size, skip=junk_reason(path, size))
            if not entry.skip:
                if nested:
                    yield from _inner_zip(lambda f=file: zipfile.ZipFile(f), entry, done)
                    continue
                _fill(entry, file.read_bytes)
            if path not in done:
                yield entry


def walk_onedrive(location: str, done: frozenset = frozenset()):
    """OneDrive folder: list it through Microsoft Graph and download one file at a time."""
    for item_id, path, size in onedrive.iter_files(location):
        nested = path.lower().endswith(".zip")
        if path in done and not nested:
            continue
        entry = Entry(path, size, skip=junk_reason(path, size))
        if not entry.skip:
            if nested:       # read with Range requests, not downloaded whole
                yield from _inner_zip(lambda i=item_id, s=size: onedrive.open_zip_item(i, s), entry, done)
                continue
            _fill(entry, lambda i=item_id: onedrive.download(i))
        if path not in done:
            yield entry


def _fill(entry: Entry, read) -> None:
    if entry.size > config.MAX_FILE_BYTES:
        entry.error = "File too large for this version"
        return
    try:
        entry.data = read()
        entry.sha256 = hashlib.sha256(entry.data).hexdigest()
    except onedrive.OneDriveSignInError:
        raise                                   # stop the run; do not mark every file failed
    except Exception as exc:
        entry.error = f"Could not read: {type(exc).__name__}"


def _inner_zip(opener, entry: Entry, done: frozenset):
    try:
        zf = opener()
    except onedrive.OneDriveSignInError:
        raise
    except Exception as exc:
        entry.error = f"Could not open ZIP: {type(exc).__name__}"
        if entry.path not in done:
            yield entry
        return
    yield from walk(zf, entry.path + "!/", 1, done)

"""Walk a normal (not zipped) folder, on this Mac or in OneDrive, one file at a time.

Yields the same Entry records as the ZIP walker, with paths relative to the chosen folder.
ZIP files found inside the folder are opened too ("case/old.zip!/file.pdf").
"""
import os
import zipfile
from pathlib import Path

from backend.archive import onedrive
from backend.archive.zip_extractor import Entry, fill, junk_reason, walk


def walk_folder(root: Path, done: frozenset = frozenset(), lazy: bool = False):
    """Local folder. Links (symlinks) are not followed, so nothing outside the folder is read.
    lazy: entries come with `load` instead of bytes (see zip_extractor)."""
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
                    yield from _inner_zip(lambda f=file: zipfile.ZipFile(f), entry, done, lazy)
                    continue
                _fill(entry, file.read_bytes, lazy)
            if path not in done:
                yield entry


def walk_onedrive(location: str, done: frozenset = frozenset(), lazy: bool = False):
    """OneDrive folder: list it through Microsoft Graph; files are downloaded one by one, or
    (lazy) by the caller, several at a time."""
    for item_id, path, size in onedrive.iter_files(location):
        nested = path.lower().endswith(".zip")
        if path in done and not nested:
            continue
        entry = Entry(path, size, skip=junk_reason(path, size))
        if not entry.skip:
            if nested:       # read with Range requests, not downloaded whole
                yield from _inner_zip(lambda i=item_id, s=size: onedrive.open_zip_item(i, s), entry, done, lazy)
                continue
            _fill(entry, lambda i=item_id: onedrive.download(i), lazy)
        if path not in done:
            yield entry


def _fill(entry: Entry, read, lazy: bool) -> None:
    entry.load = read
    if not lazy:
        fill(entry)


def _inner_zip(opener, entry: Entry, done: frozenset, lazy: bool = False):
    try:
        zf = opener()
    except onedrive.OneDriveSignInError:
        raise
    except Exception as exc:
        entry.error = f"Could not open ZIP: {type(exc).__name__}"
        if entry.path not in done:
            yield entry
        return
    yield from walk(zf, entry.path + "!/", 1, done, opener=opener if lazy else None)

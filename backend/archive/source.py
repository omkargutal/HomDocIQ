"""One entry point for every source: a ZIP or a normal folder, on this Mac or in OneDrive."""
import zipfile
from pathlib import Path

from backend.archive import onedrive
from backend.archive.folder_source import walk_folder, walk_onedrive
from backend.archive.zip_extractor import walk


def walk_source(location: str, done: frozenset = frozenset(), lazy: bool = False):
    """lazy: entries come with `load` instead of bytes, so the caller decides which to fetch and
    fetches them in parallel (backend/workers/pipeline.py). Default: bytes read one file at a time."""
    if onedrive.is_remote(location):
        if location.lower().endswith(".zip"):
            info = onedrive.locate(location)
            again = (lambda: onedrive.open_zip_item(info["id"], info["size"])) if lazy else None
            return walk(onedrive.open_zip_item(info["id"], info["size"]), done=done, opener=again)
        return walk_onedrive(location, done=done, lazy=lazy)
    if Path(location).is_dir():
        return walk_folder(Path(location), done=done, lazy=lazy)
    return walk(location, done=done, opener=(lambda: zipfile.ZipFile(location)) if lazy else None)

"""One entry point for every source: a ZIP or a normal folder, on this Mac or in OneDrive."""
from pathlib import Path

from backend.archive import onedrive
from backend.archive.folder_source import walk_folder, walk_onedrive
from backend.archive.zip_extractor import walk


def walk_source(location: str, done: frozenset = frozenset()):
    if onedrive.is_remote(location):
        if location.lower().endswith(".zip"):
            return walk(onedrive.open_zip(location), done=done)
        return walk_onedrive(location, done=done)
    if Path(location).is_dir():
        return walk_folder(Path(location), done=done)
    return walk(location, done=done)

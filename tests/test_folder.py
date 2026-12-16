"""Normal folders as a source, local and OneDrive (Graph is replaced by made-up data)."""
import io
import zipfile

from backend.archive import onedrive
from backend.archive.source import walk_source
from backend.reports.excel import file_location


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_local_folder(tmp_path):
    root = tmp_path / "cases"
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "one.txt").write_text("made up one")
    (root / "a" / "b" / "two.txt").write_text("made up two")
    (root / "a" / ".DS_Store").write_text("x")
    (root / "old.zip").write_bytes(_zip({"in.txt": "made up three"}))
    (tmp_path / "secret.txt").write_text("outside")
    (root / "link.txt").symlink_to(tmp_path / "secret.txt")

    entries = list(walk_source(str(root)))
    assert sorted(e.path for e in entries if not e.skip) == ["a/b/two.txt", "a/one.txt", "old.zip!/in.txt"]
    assert [e.path for e in entries if e.skip] == ["a/.DS_Store"]
    assert all(e.data and e.sha256 for e in entries if not e.skip)
    again = walk_source(str(root), done=frozenset(e.path for e in entries))
    assert list(again) == []

    text, link = file_location(str(root), "a/b/two.txt")
    assert text == str(root / "a" / "b" / "two.txt") and link.endswith("/a/b/two.txt")
    text, link = file_location(str(root), "old.zip!/in.txt")
    assert text == f"{root / 'old.zip'} > in.txt" and link.endswith("/cases")


def test_onedrive_folder(monkeypatch, tmp_path):
    files = {"1": b"made up one", "2": b"made up two"}
    tree = {"top": [{"id": "1", "name": "one.txt", "size": 11, "file": {}},
                    {"id": "sub", "name": "b", "folder": {}}],
            "sub": [{"id": "2", "name": "two.txt", "size": 11, "file": {}}]}
    monkeypatch.setattr(onedrive, "locate", lambda loc: {"id": "top", "is_folder": True})
    monkeypatch.setattr(onedrive, "_graph", lambda url: {"value": tree[url.split("/items/")[1].split("/")[0]]})
    monkeypatch.setattr(onedrive, "download", files.__getitem__)
    monkeypatch.setattr(onedrive, "LOCAL_SYNC", tmp_path)          # nothing synced here

    entries = list(walk_source("onedrive:/Cases"))
    assert [(e.path, e.data) for e in entries] == [("one.txt", b"made up one"), ("b/two.txt", b"made up two")]
    assert [e.path for e in walk_source("onedrive:/Cases", done=frozenset({"one.txt"}))] == ["b/two.txt"]

    text, link = file_location("onedrive:/Cases", "b/two.txt", "https://example.test/cases")
    assert (text, link) == ("onedrive:/Cases/b/two.txt", "https://example.test/cases")

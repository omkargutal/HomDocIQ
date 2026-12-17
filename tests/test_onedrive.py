"""remotezip reading through a local stand-in for OneDrive (no Microsoft account needed).

The stand-in answers Range requests only, counts the bytes it sends, and expires the first
download link after a few requests, as OneDrive's links expire after about an hour.
"""
import io
import os
import re
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.archive import onedrive
from backend.archive.zip_extractor import walk


def _zip_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(20):
            # random filler so the ZIP is too big for remotezip's first 64 KB read
            z.writestr(f"case/file{i:02d}.txt", f"made-up document {i} ".encode() + os.urandom(30_000))
        z.writestr("case/__MACOSX/._x", b"junk")
    return buf.getvalue()


@pytest.fixture
def server():
    blob = _zip_bytes()
    state = {"sent": 0, "requests": 0, "expired": set()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            state["requests"] += 1
            if self.path in state["expired"] or (self.path == "/link1" and state["requests"] > 3):
                state["expired"].add(self.path)
                self.send_response(403)
                self.end_headers()
                return
            m = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if not m:                      # whole-file downloads are refused: Range only
                self.send_response(400)
                self.end_headers()
                return
            start = int(m[1])
            end = min(int(m[2]) if m[2] else len(blob) - 1, len(blob) - 1)
            part = blob[start:end + 1]
            state["sent"] += len(part)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(blob)}")
            self.send_header("Content-Length", str(len(part)))
            self.end_headers()
            self.wfile.write(part)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", blob, state
    httpd.shutdown()


def test_reads_zip_with_range_requests_and_renews_link(server, monkeypatch):
    base, blob, state = server
    links = iter([f"{base}/link1", f"{base}/link2"])
    monkeypatch.setattr(onedrive, "locate", lambda loc: {"id": "x", "name": "t.zip", "size": len(blob),
                                                          "web_url": None, "folder_url": "https://example.test/f"})
    monkeypatch.setattr(onedrive, "_download_url", lambda item_id: next(links))
    monkeypatch.setattr(onedrive.time, "sleep", lambda s: None)

    entries = list(walk(onedrive.open_archive("onedrive:/Cases/t.zip")))
    docs = [e for e in entries if not e.skip]
    assert len(docs) == 20 and all(e.data and e.sha256 for e in docs)
    assert docs[5].data.startswith(b"made-up document 5 ")
    assert "/link1" in state["expired"]              # the first link expired and a new one was used
    assert len(blob) > 500_000 and state["requests"] > 20
    assert state["sent"] < 2 * len(blob)             # pieces were fetched, not repeated whole downloads


def test_resume_skips_done_files(server, monkeypatch):
    base, blob, state = server
    monkeypatch.setattr(onedrive, "locate", lambda loc: {"id": "x", "name": "t.zip", "size": len(blob),
                                                          "web_url": None, "folder_url": None})
    monkeypatch.setattr(onedrive, "_download_url", lambda item_id: f"{base}/link2")
    done = frozenset(f"case/file{i:02d}.txt" for i in range(18))
    entries = [e for e in walk(onedrive.open_archive("onedrive:/t.zip"), done=done) if not e.skip]
    assert [e.path for e in entries] == ["case/file18.txt", "case/file19.txt"]


def test_locations():
    assert onedrive.to_remote("onedrive:/A.zip") == "onedrive:/A.zip"
    assert onedrive.to_remote(str(onedrive.LOCAL_SYNC / "A - MAPS.zip")) == "onedrive:/A - MAPS.zip"
    with pytest.raises(onedrive.OneDriveError):
        onedrive._remote_path("onedrive:/../secret.zip")
    with pytest.raises(onedrive.OneDriveError):
        onedrive.to_remote("/tmp/x.zip")


def test_work_account_sync_folder_and_status(tmp_path, monkeypatch):
    cloud = tmp_path / "Library" / "CloudStorage"
    (cloud / "OneDrive-Personal").mkdir(parents=True)
    (cloud / "OneDrive-SCIKIQ").mkdir()
    monkeypatch.setattr(onedrive.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("ONEDRIVE_SYNC_FOLDER", raising=False)
    monkeypatch.setattr(onedrive, "WORK", True)
    assert onedrive._sync_folder().name == "OneDrive-SCIKIQ"
    monkeypatch.setattr(onedrive, "WORK", False)
    assert onedrive._sync_folder().name == "OneDrive-Personal"
    monkeypatch.setenv("ONEDRIVE_SYNC_FOLDER", str(tmp_path / "elsewhere"))
    assert onedrive._sync_folder() == tmp_path / "elsewhere"

    monkeypatch.setattr(onedrive, "_graph", lambda url: {"driveType": "business",
                                                         "owner": {"user": {"displayName": "Made Up"}}})
    assert onedrive.status() == {"owner": "Made Up", "kind": "work OneDrive", "work": True}


def test_sign_in_problems_in_plain_words():
    assert "IT admin must approve" in onedrive._sign_in_problem(
        {"error_description": "AADSTS65001: The user or administrator has not consented"})
    assert "not allowed" in onedrive._sign_in_problem({"error_description": "AADSTS50020: User account from identity provider"})
    assert onedrive._sign_in_problem({}) == "Sign-in failed"

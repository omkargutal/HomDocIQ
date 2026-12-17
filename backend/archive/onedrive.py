"""Read ZIPs and folders straight from OneDrive (ZIPs with HTTP Range requests through remotezip).

Only the ZIP's table of contents and the files being processed are downloaded; the ZIP itself is
never stored on this computer. Each file's bytes stay in memory on this Mac and go only to the
local readers and the local AI.

Setup (see docs/onedrive-work-accounts.md):
  1. Register an app in Microsoft Entra (public client, Microsoft Graph Files.Read).
  2. Put its id in .env as ONEDRIVE_CLIENT_ID, and ONEDRIVE_AUTHORITY for the kind of account:
       https://login.microsoftonline.com/organizations   work or school accounts (company OneDrive)
       https://login.microsoftonline.com/consumers       personal Microsoft accounts
       https://login.microsoftonline.com/common          both (the app must allow both)
  3. python -m backend.archive.onedrive login      then  status  to see who is signed in

Sources in OneDrive are written as  onedrive:/Folder/name.zip  or  onedrive:/Folder
(path from the OneDrive root).
"""
import json
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import requests
from remotezip import RemoteFetcher, RemoteIOError, RemoteZip

from backend import config

PREFIX = "onedrive:"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Files.Read"]
AUTHORITY = os.getenv("ONEDRIVE_AUTHORITY", "https://login.microsoftonline.com/consumers")
TOKEN_CACHE = config.DATA / "onedrive_token.json"   # sign-in token; data/ is never committed
WORK = "consumers" not in AUTHORITY


def _sync_folder() -> Path:
    """Where the OneDrive app keeps its synced copy on this computer (used for links in the report).
    ONEDRIVE_SYNC_FOLDER in .env wins; otherwise the usual place on a Mac or on Windows."""
    if folder := os.getenv("ONEDRIVE_SYNC_FOLDER"):
        return Path(folder).expanduser()
    if os.name == "nt":
        found = os.getenv("OneDriveCommercial" if WORK else "OneDriveConsumer") or os.getenv("OneDrive")
        if found:
            return Path(found)
    cloud = Path.home() / "Library" / "CloudStorage"
    if WORK and cloud.is_dir():       # a work OneDrive syncs to OneDrive-<company name>
        business = sorted(p for p in cloud.glob("OneDrive-*") if p.name != "OneDrive-Personal")
        if business:
            return business[0]
    return cloud / "OneDrive-Personal"


LOCAL_SYNC = _sync_folder()


class OneDriveError(Exception):
    pass


class OneDriveSignInError(OneDriveError):
    pass


def is_remote(location: str) -> bool:
    return location.startswith(PREFIX)


def to_remote(location: str) -> str:
    """Accept onedrive:/x.zip, or a path in the Mac's synced OneDrive folder, and return onedrive:/x.zip."""
    if is_remote(location):
        return location
    path = Path(location).expanduser().resolve()
    if path.is_relative_to(LOCAL_SYNC.resolve()):
        return PREFIX + "/" + path.relative_to(LOCAL_SYNC.resolve()).as_posix()
    raise OneDriveError("Not a OneDrive location")


def _remote_path(location: str) -> str:
    path = location[len(PREFIX):].strip("/")
    if not path or ".." in path.split("/"):
        raise OneDriveError("Bad OneDrive path")
    return path


# ---------- sign-in ----------

def _app():
    import msal

    client_id = os.getenv("ONEDRIVE_CLIENT_ID")
    if not client_id:
        raise OneDriveSignInError("ONEDRIVE_CLIENT_ID is not set (see README, 'Reading ZIPs from OneDrive')")
    cache = msal.SerializableTokenCache()
    if TOKEN_CACHE.exists():
        cache.deserialize(TOKEN_CACHE.read_text())
    return msal.PublicClientApplication(client_id, authority=AUTHORITY, token_cache=cache), cache


def _save(cache):
    if cache.has_state_changed:
        TOKEN_CACHE.write_text(cache.serialize())
        TOKEN_CACHE.chmod(0o600)


def login() -> None:
    app, cache = _app()
    for account in app.get_accounts():          # one account at a time: forget an earlier sign-in
        app.remove_account(account)
    kind = {"consumers": "a personal Microsoft account", "organizations": "your work or school account"}
    wanted = next((v for k, v in kind.items() if k in AUTHORITY), "the Microsoft account that holds the files")
    print(f"Sign in with {wanted}.", flush=True)
    flow = app.initiate_device_flow(scopes=SCOPES)
    if "user_code" not in flow:
        raise OneDriveError(flow.get("error_description", "Could not start sign-in"))
    print(flow["message"], flush=True)          # "go to https://microsoft.com/devicelogin and enter …"
    result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        raise OneDriveError(_sign_in_problem(result))
    _save(cache)
    print("Signed in. The token is kept in", TOKEN_CACHE, flush=True)
    who = status()
    print(f"OneDrive of {who['owner']} ({who['kind']})", flush=True)


def _sign_in_problem(result: dict) -> str:
    """Plain words for the usual reasons a company account cannot sign in."""
    text = result.get("error_description", "") or ""
    if "AADSTS65001" in text or "AADSTS90094" in text or "admin" in text.lower() and "consent" in text.lower():
        return ("Your organization's IT admin must approve HomDocIQ first "
                "(see docs/onedrive-work-accounts.md, 'Approving the app').")
    if "AADSTS50020" in text or "AADSTS500200" in text:
        return "That account type is not allowed by ONEDRIVE_AUTHORITY in .env. Check which account you used."
    if "AADSTS7000218" in text:
        return ("The app does not allow this kind of sign-in yet: in Entra, App registrations > HomDocIQ > "
                "Authentication, set 'Allow public client flows' to Yes and save, then sign in again.")
    if "AADSTS700016" in text:
        return "ONEDRIVE_CLIENT_ID is not an app this organization can use. Check the id, and that the app allows other organizations."
    return text.split("\n")[0] or "Sign-in failed"


def status() -> dict:
    """Whose OneDrive is signed in, and whether it is a work or personal one."""
    drive = _graph(f"{GRAPH}/me/drive?select=driveType,owner")
    owner = (drive.get("owner") or {}).get("user") or {}
    kind = "personal OneDrive" if drive.get("driveType") == "personal" else "work OneDrive"
    return {"owner": owner.get("displayName") or "unknown", "kind": kind, "work": kind == "work OneDrive"}


_token_lock = threading.Lock()      # several download threads; one refresh and one cache write at a time


def _token() -> str:
    with _token_lock:
        app, cache = _app()
        accounts = app.get_accounts()
        result = app.acquire_token_silent(SCOPES, account=accounts[0]) if accounts else None
        if not result or "access_token" not in result:
            raise OneDriveSignInError("Not signed in to OneDrive (or ONEDRIVE_AUTHORITY changed since): "
                                      "run  python -m backend.archive.onedrive login")
        _save(cache)
        return result["access_token"]


def _graph(url: str, retries: int = 4) -> dict:
    for attempt in range(retries):
        res = requests.get(url, headers={"Authorization": f"Bearer {_token()}"}, timeout=60)
        if res.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
            time.sleep(int(res.headers.get("Retry-After", 2 ** attempt)))
            continue
        if res.status_code == 404:
            raise OneDriveError("Not found in OneDrive")
        res.raise_for_status()
        return res.json()
    raise OneDriveError("OneDrive did not answer")


# ---------- files ----------

def locate(location: str) -> dict:
    """Name, size and links of a ZIP or a folder in OneDrive."""
    item = _graph(f"{GRAPH}/me/drive/root:/{quote(_remote_path(location))}")
    if "file" not in item and "folder" not in item:
        raise OneDriveError("That OneDrive item is not a file or a folder")
    is_folder = "folder" in item
    folder_url = item.get("webUrl")
    if not is_folder:
        folder_url = _graph(f"{GRAPH}/me/drive/items/{item['parentReference']['id']}?select=webUrl").get("webUrl")
    return {"id": item["id"], "name": item["name"], "size": item.get("size", 0), "is_folder": is_folder,
            "web_url": item.get("webUrl"), "folder_url": folder_url}


def iter_files(location: str):
    """(item id, path inside the folder, size) for every file in a OneDrive folder and its subfolders."""
    top = locate(location)
    if not top["is_folder"]:
        raise OneDriveError("That OneDrive item is not a folder")
    waiting = [(top["id"], "")]
    while waiting:
        folder_id, prefix = waiting.pop()
        url = f"{GRAPH}/me/drive/items/{folder_id}/children?$top=200&select=id,name,size,file,folder"
        items = []
        while url:
            page = _graph(url)
            items += page.get("value", [])
            url = page.get("@odata.nextLink")
        items.sort(key=lambda i: i["name"])
        for it in items:
            if "file" in it:
                yield it["id"], prefix + it["name"], it.get("size", 0)
        waiting += [(it["id"], prefix + it["name"] + "/") for it in reversed(items) if "folder" in it]


def list_zips(folder: str = "") -> list[dict]:
    folder = folder.strip("/")
    url = f"{GRAPH}/me/drive/root:/{quote(folder)}:/children" if folder else f"{GRAPH}/me/drive/root/children"
    url += "?$top=200&select=name,size,file,folder"
    found = []
    while url:
        page = _graph(url)
        for it in page.get("value", []):
            if "file" in it and it["name"].lower().endswith(".zip"):
                found.append({"location": f"{PREFIX}/{folder + '/' if folder else ''}{it['name']}", "size": it["size"]})
        url = page.get("@odata.nextLink")
    return found


def _download_url(item_id: str) -> str:
    # A short-lived, pre-signed link (about an hour). It is a secret: never log it.
    item = _graph(f"{GRAPH}/me/drive/items/{item_id}?select=id,@microsoft.graph.downloadUrl")
    return item["@microsoft.graph.downloadUrl"]


class _Fetcher(RemoteFetcher):
    """remotezip fetcher that gets a new download link when the old one expires, and retries
    network drops, so a long run over a 60 GB ZIP does not stop after an hour."""

    def __init__(self, url, session=None, support_suffix_range=True, item_id=None, size=None, **kwargs):
        super().__init__(url, session, support_suffix_range, **kwargs)
        self._item_id, self._size = item_id, size

    def get_file_size(self):
        return self._size

    def _request(self, kwargs):
        kwargs = {**kwargs, "timeout": (30, 300)}
        for attempt in range(5):
            try:
                return super()._request(kwargs)
            except requests.HTTPError as exc:
                code = exc.response.status_code if exc.response is not None else 0
                if code in (401, 403, 404, 410):          # link expired: ask OneDrive for a new one
                    self._url = _download_url(self._item_id)
                elif code not in (429, 500, 502, 503, 504):
                    raise
            except (requests.ConnectionError, requests.Timeout):
                pass
            if attempt == 4:
                raise RemoteIOError("OneDrive download kept failing")
            time.sleep(2 ** attempt)


def download(item_id: str, retries: int = 5) -> bytes:
    """One whole file, into memory."""
    for attempt in range(retries):
        try:
            res = requests.get(_download_url(item_id), headers={"User-Agent": "HomDocIQ"}, timeout=(30, 300))
            res.raise_for_status()
            return res.content
        except requests.RequestException:
            if attempt == retries - 1:
                raise OneDriveError("OneDrive download kept failing") from None   # the link is secret
            time.sleep(2 ** attempt)


def open_zip_item(item_id: str, size: int) -> RemoteZip:
    return RemoteZip(_download_url(item_id), fetcher=_Fetcher, support_suffix_range=False,
                     item_id=item_id, size=size, headers={"User-Agent": "HomDocIQ"})


def open_zip(location: str) -> RemoteZip:
    info = locate(location)
    return open_zip_item(info["id"], info["size"])


def open_archive(location: str):
    """A ZipFile for any archive location: a local path or onedrive:/…"""
    import zipfile

    return open_zip(location) if is_remote(location) else zipfile.ZipFile(location)


def _main(argv):
    if argv[:1] == ["login"]:
        login()
    elif argv[:1] == ["status"]:
        who = status()
        print(f"Signed in: OneDrive of {who['owner']} ({who['kind']})")
        print(f"Synced copy on this computer, for report links: {LOCAL_SYNC}"
              f"{'' if LOCAL_SYNC.is_dir() else ' (not found; links open OneDrive on the web)'}")
    elif argv[:1] == ["list"]:
        for z in list_zips(argv[1] if len(argv) > 1 else ""):
            print(f"{z['size'] / 2**30:8.2f} GB  {z['location']}")
    else:
        print(__doc__)


if __name__ == "__main__":
    try:
        _main(sys.argv[1:])
    except OneDriveError as exc:
        sys.exit(str(exc))

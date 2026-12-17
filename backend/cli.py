"""Run a ZIP or a folder and write the Excel report.

  python -m backend.cli path/to.zip report.xlsx                 text extraction, then local AI
  python -m backend.cli path/to/folder report.xlsx              a normal folder works the same way
  python -m backend.cli "onedrive:/Cases" report.xlsx           a OneDrive folder
  python -m backend.cli path/to.zip report.xlsx --no-ai         extraction only
  python -m backend.cli path/to.zip report.xlsx --every 250 --limit 30     pilot sample
  python -m backend.cli "onedrive:/A - MORTGAGE MAPS.zip" report.xlsx     straight from OneDrive (Range requests)
"""
import argparse
import time
from pathlib import Path

from sqlalchemy import func, select

from backend import config
from backend.archive import onedrive
from backend.database.models import Archive, Base, Document, make_session
from backend.reports.excel import build_report
from backend.workers.pipeline import run_archive


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="ZIP or folder, local or onedrive:/…")
    ap.add_argument("report")
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--onedrive", action="store_true", help="read a path in the synced OneDrive folder from OneDrive itself")
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    if args.source.startswith("onedrive:") or args.onedrive:
        location = onedrive.to_remote(args.source)
        info = onedrive.locate(location)
        name, link = info["name"], info["folder_url"]
        kind = "folder, one file at a time" if info["is_folder"] else "ZIP, read with Range requests"
        print(f"OneDrive: {name}, {info['size'] / 2**30:.2f} GB, {kind}", flush=True)
    else:
        source = Path(args.source).resolve()
        if not (source.is_dir() or (source.is_file() and source.suffix.lower() == ".zip")):
            raise SystemExit("The source must be a ZIP file or a folder")
        location, name, link = str(source), source.name, None
    Session = make_session()
    Base.metadata.create_all(Session.kw["bind"])
    with Session() as db:
        archive = db.scalars(select(Archive).where(Archive.location == location)).first()
        if not archive:
            archive = Archive(name=name, location=location)
            db.add(archive)
        archive.link = link or archive.link
        db.commit()
    print(f"Parallel: {config.DOWNLOAD_WORKERS} downloads, {config.EXTRACT_WORKERS} readers, "
          f"{0 if args.no_ai else config.AI_WORKERS} AI documents at once", flush=True)
    started = time.time()
    status = {}

    def read_done():
        with Session() as db:
            a = db.get(Archive, archive.id)
            status["read"] = time.time() - started
            print(f"Archive {a.status} {a.error or ''} (reading took {status['read'] / 60:.1f} min)", flush=True)

    done = run_archive(Session, archive.id, ai=not args.no_ai, read={"every": args.every, "limit": args.limit},
                       on_read_done=read_done)
    build_report(Session, args.report, archive_ids=[archive.id])
    with Session() as db:
        counts = dict(db.execute(select(Document.status, func.count()).where(
            Document.archive_id == archive.id).group_by(Document.status)).all())
    print(f"AI did {done} documents. Files by status: {counts}")
    print(f"Report written: {args.report} (total {(time.time() - started) / 60:.1f} min)")


if __name__ == "__main__":
    main()

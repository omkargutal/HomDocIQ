"""Run one flow run: read the source, run the AI steps, write the report, and keep the run's
progress and log up to date in the database for the dashboard."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, func, select

from backend import config, flows
from backend.archive import onedrive
from backend.database.models import Archive, Document, Run
from backend.reports.excel import build_report
from backend.workers.pipeline import run_archive

LOG_LINES = 300


class SourceError(Exception):
    pass


def resolve_source(plan: flows.Plan) -> tuple[str, str, str | None]:
    """(location, name, web link) of the flow's source. Raises SourceError when it cannot be used."""
    if plan.source_type == "onedrive":
        location = onedrive.PREFIX + "/" + onedrive._remote_path(plan.source_path)
        try:
            info = onedrive.locate(location)
        except onedrive.OneDriveError as exc:
            raise SourceError(f"OneDrive: {exc}") from None
        if not info["is_folder"] and not info["name"].lower().endswith(".zip"):
            raise SourceError("OneDrive: that is not a ZIP file or a folder")
        return location, info["name"], info["folder_url"]
    raw = Path(plan.source_path).expanduser()
    if raw.is_absolute():      # inside one of the SOURCE_FOLDERS from .env
        path = raw.resolve()
        allowed = any(path.is_relative_to(root) for root in config.SOURCE_FOLDERS)
    else:                      # a name inside data/archives
        path = (config.ARCHIVE_ROOT / raw).resolve()
        allowed = path.is_relative_to(config.ARCHIVE_ROOT) and path != config.ARCHIVE_ROOT
    if not allowed:
        raise SourceError("The source must be inside the data/archives folder, or a folder listed in SOURCE_FOLDERS in .env")
    if plan.source_type == "zip" and not (path.is_file() and path.suffix.lower() == ".zip"):
        raise SourceError(f"No ZIP file named {plan.source_path} in data/archives")
    if plan.source_type == "folder" and not path.is_dir():
        raise SourceError(f"No folder named {plan.source_path} in data/archives")
    return str(path), path.name, None


def report_file(run_id: int, name: str) -> Path:
    stem = Path(name).stem
    return config.DATA / "reports" / f"{stem}-run{run_id}.xlsx"


class _Tracker:
    """Writes progress at most once a second and checks for a stop request."""
    CHECK_EVERY = 1.0

    def __init__(self, Session, run_id: int):
        self.Session, self.run_id = Session, run_id
        self.last_write = self.last_check = 0.0
        self.stopping = False

    def update(self, force: bool = True, line: str | None = None, **fields) -> None:
        if not force and time.time() - self.last_write < 1:
            return
        self.last_write = time.time()
        with self.Session() as db:
            run = db.get(Run, self.run_id)
            for key, value in fields.items():
                setattr(run, key, value)
            if line:
                lines = (run.log.splitlines() if run.log else []) + [f"{time.strftime('%H:%M:%S')} {line}"]
                run.log = "\n".join(lines[-LOG_LINES:])
            db.commit()

    def should_stop(self) -> bool:
        if not self.stopping and time.time() - self.last_check >= self.CHECK_EVERY:
            self.last_check = time.time()
            with self.Session() as db:
                self.stopping = db.get(Run, self.run_id).status == "stopping"
        return self.stopping


def _finish(t: _Tracker, status: str, line: str, **fields) -> None:
    t.update(line=line, status=status, finished_at=datetime.now(timezone.utc), **fields)


def execute_run(Session, run_id: int) -> str:
    """Runs (or continues) a run. Returns its final status."""
    t = _Tracker(Session, run_id)
    with Session() as db:
        run = db.get(Run, run_id)
        definition, fresh = json.loads(run.definition), run.fresh
        if run.status == "stopping":
            _finish(t, "stopped", "Stopped before it started")
            return "stopped"
    errors, plan = flows.validate(definition)
    if errors:
        _finish(t, "failed", "Flow is not valid: " + "; ".join(errors), error="; ".join(errors)[:1000])
        return "failed"
    t.update(status="running", line="Started")
    try:
        location, name, link = resolve_source(plan)
        with Session() as db:
            archive = db.scalars(select(Archive).where(Archive.location == location)).first()
            if not archive:
                archive = Archive(name=name, location=location)
                db.add(archive)
            archive.link = link or archive.link
            db.flush()
            if fresh:
                db.execute(delete(Document).where(Document.archive_id == archive.id))
                archive.status = "pending"
                fresh = False
            db.commit()
            archive_id = archive.id
        with Session() as db:      # a continued run must not wipe what it already did
            db.get(Run, run_id).fresh = False
            db.commit()

        t.update(stage="read", archive_id=archive_id, line=f"Reading {location}"
                 + (" (the AI starts on the first documents while the rest are read)" if plan.ai else ""))

        def read_done():      # the AI may still be working on what was read
            with Session() as db:
                n = db.scalar(select(func.count()).where(Document.archive_id == archive_id))
            t.update(read_done=n, line=f"Read {n} files")
            if plan.ai:
                t.update(stage="ai")

        done = run_archive(Session, archive_id, ai=bool(plan.ai), ai_options=plan.ai or None,
                           read={"workers": plan.workers, "every": plan.every, "limit": plan.limit,
                                 "options": plan.extract},
                           on_read=lambda n: t.update(force=False, read_done=n),
                           on_ai=lambda d, n: t.update(force=False, ai_done=d, ai_total=n),
                           on_read_done=read_done, should_stop=t.should_stop)
        with Session() as db:
            archive = db.get(Archive, archive_id)
            read_done_count = db.scalar(select(func.count()).where(Document.archive_id == archive_id))
            status, error = archive.status, archive.error
        t.update(read_done=read_done_count)
        if status == "failed":
            _finish(t, "failed", f"Reading failed: {error}", error=error)
            return "failed"
        if status == "stopped" or t.should_stop():
            _finish(t, "stopped", f"Stopped after reading {read_done_count} files and the AI doing {done}. "
                                  "Run again to continue.")
            return "stopped"

        if plan.ai:
            t.update(ai_done=done, line=f"AI done: {done} documents")
        else:
            t.update(line="No AI steps in this flow")

        t.update(stage="report")
        target = report_file(run_id, plan.report_name)
        build_report(Session, target, archive_ids=[archive_id])
        with Session() as db:
            counts = dict(db.execute(select(Document.status, func.count()).where(
                Document.archive_id == archive_id).group_by(Document.status)).all())
        _finish(t, "completed", f"Report written: data/reports/{target.name}",
                report_path=str(target), counts=json.dumps(counts))
        return "completed"
    except SourceError as exc:
        _finish(t, "failed", str(exc), error=str(exc))
    except Exception as exc:      # keep the worker alive; the reason is shown in the dashboard
        message = f"{type(exc).__name__}: {exc}"[:500]
        _finish(t, "failed", f"Failed: {message}", error=message)
    return "failed"

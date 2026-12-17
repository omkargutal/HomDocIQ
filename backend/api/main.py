"""HTTP API for the dashboard. It saves flows and starts runs; the worker does the processing.

No sign-in yet (Microsoft Entra ID comes later), so run it on 127.0.0.1 only.
"""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend import config, flows
from backend.ai import llm
from backend.archive import onedrive
from backend.database.models import Base, Document, Flow, Run, make_session
from backend.workers.flow_runner import SourceError, resolve_source

app = FastAPI(title="HomDocIQ")
Session = make_session()
Base.metadata.create_all(Session.kw["bind"])
ACTIVE = ("queued", "running", "stopping")


class FlowBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    definition: dict


class RunBody(BaseModel):
    fresh: bool = False


def _flow_out(f: Flow) -> dict:
    definition = json.loads(f.definition)
    problems = flows.check(definition)[0]
    return {"id": f.id, "name": f.name, "definition": definition, "errors": [p["message"] for p in problems],
            "problems": problems,
            "updated_at": f.updated_at.isoformat()}


def _run_out(r: Run) -> dict:
    return {"id": r.id, "flow_id": r.flow_id, "status": r.status, "stage": r.stage, "read_done": r.read_done,
            "ai_done": r.ai_done, "ai_total": r.ai_total, "error": r.error, "log": r.log.splitlines() if r.log else [],
            "counts": json.loads(r.counts) if r.counts else None, "has_report": bool(r.report_path),
            "report_name": Path(r.report_path).name if r.report_path else None,
            "definition": json.loads(r.definition), "created_at": r.created_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None}


def _get(db, model, item_id: int):
    item = db.get(model, item_id)
    if not item:
        raise HTTPException(404, "Not found")
    return item


# ---------- steps and sources ----------

@app.get("/api/catalog")
def catalog():
    """The steps the flow editor offers, with their settings, and what this computer has set up."""
    return {"steps": flows.CATALOG, "default_flow": flows.default_flow(),
            "environment": {"ai_server": llm.server_configured(),
                            "ai_server_unencrypted": bool(config.AI_ALLOW_HTTP),
                            "onedrive_ready": bool(os.getenv("ONEDRIVE_CLIENT_ID")) and onedrive.TOKEN_CACHE.is_file()}}


@app.get("/api/sources/local")
def local_sources():
    """ZIP files and folders directly inside data/archives (value: the name) and inside each of the
    SOURCE_FOLDERS from .env (value: the full path)."""
    found = []
    for root in [config.ARCHIVE_ROOT, *config.SOURCE_FOLDERS]:
        extra = root != config.ARCHIVE_ROOT
        try:
            items = sorted(p for p in root.iterdir() if not p.name.startswith(".")) if root.is_dir() else []
        except OSError:
            items = []
        for p in items:
            if p.is_symlink() or not (p.is_dir() or p.suffix.lower() == ".zip"):
                continue
            found.append({"name": p.name, "type": "folder" if p.is_dir() else "zip",
                          "value": str(p) if extra else p.name, "place": root.name if extra else "data/archives"})
    return found


_onedrive_status: dict = {}


@app.get("/api/onedrive/status")
def onedrive_status():
    """Whose OneDrive is signed in. Asked of Microsoft at most every 5 minutes."""
    if _onedrive_status.get("until", 0) > time.time():
        return _onedrive_status["value"]
    try:
        value = {"signed_in": True, **onedrive.status()}
    except onedrive.OneDriveError as exc:
        value = {"signed_in": False, "problem": str(exc)}
    except Exception:
        value = {"signed_in": False, "problem": "Could not reach OneDrive"}
    _onedrive_status.update(value=value, until=time.time() + (300 if value["signed_in"] else 15))
    return value


@app.get("/api/sources/onedrive")
def onedrive_sources(folder: str = ""):
    try:
        return onedrive.list_zips(folder)
    except onedrive.OneDriveError as exc:
        raise HTTPException(400, str(exc))
    except Exception:
        raise HTTPException(502, "Could not reach OneDrive")


# ---------- flows ----------

@app.get("/api/flows")
def list_flows():
    with Session() as db:
        return [_flow_out(f) for f in db.scalars(select(Flow).order_by(Flow.updated_at.desc()))]


@app.post("/api/flows/check")
def check_flow(definition: dict):
    """Problems with a flow that is being edited, before it is saved."""
    problems = flows.check(definition)[0]
    return {"errors": [p["message"] for p in problems], "problems": problems}


@app.post("/api/flows", status_code=201)
def create_flow(body: FlowBody):
    with Session() as db:
        flow = Flow(name=body.name.strip(), definition=json.dumps(body.definition))
        db.add(flow)
        db.commit()
        return _flow_out(flow)


@app.get("/api/flows/{flow_id}")
def get_flow(flow_id: int):
    with Session() as db:
        return _flow_out(_get(db, Flow, flow_id))


@app.put("/api/flows/{flow_id}")
def update_flow(flow_id: int, body: FlowBody):
    with Session() as db:
        flow = _get(db, Flow, flow_id)
        flow.name, flow.definition = body.name.strip(), json.dumps(body.definition)
        flow.updated_at = datetime.now(timezone.utc)
        db.commit()
        return _flow_out(flow)


@app.delete("/api/flows/{flow_id}", status_code=204)
def delete_flow(flow_id: int):
    with Session() as db:
        flow = _get(db, Flow, flow_id)
        if db.scalars(select(Run.id).where(Run.flow_id == flow_id, Run.status.in_(ACTIVE))).first():
            raise HTTPException(409, "Stop this flow's run before deleting it")
        for run in db.scalars(select(Run).where(Run.flow_id == flow_id)):
            db.delete(run)
        db.delete(flow)
        db.commit()


# ---------- runs ----------

@app.post("/api/flows/{flow_id}/runs", status_code=201)
def start_run(flow_id: int, body: RunBody):
    with Session() as db:
        flow = _get(db, Flow, flow_id)
        definition = json.loads(flow.definition)
        errors, plan = flows.validate(definition)
        if errors:
            raise HTTPException(400, "; ".join(errors))
        try:
            resolve_source(plan)
        except SourceError as exc:
            raise HTTPException(400, str(exc))
        if db.scalars(select(Run.id).where(Run.flow_id == flow_id, Run.status.in_(ACTIVE))).first():
            raise HTTPException(409, "This flow is already running")
        run = Run(flow_id=flow_id, definition=flow.definition, fresh=body.fresh, log="")
        db.add(run)
        db.commit()
        return _run_out(run)


@app.get("/api/runs")
def list_runs(flow_id: int | None = None, limit: int = 20):
    query = select(Run).order_by(Run.id.desc()).limit(max(1, min(limit, 100)))
    if flow_id is not None:
        query = query.where(Run.flow_id == flow_id)
    with Session() as db:
        return [_run_out(r) for r in db.scalars(query)]


@app.get("/api/runs/{run_id}")
def get_run(run_id: int):
    with Session() as db:
        return _run_out(_get(db, Run, run_id))


@app.post("/api/runs/{run_id}/stop")
def stop_run(run_id: int):
    with Session() as db:
        run = _get(db, Run, run_id)
        if run.status == "queued":
            run.status, run.finished_at = "stopped", datetime.now(timezone.utc)
        elif run.status == "running":
            run.status = "stopping"
        db.commit()
        return _run_out(run)


@app.get("/api/runs/{run_id}/documents")
def run_documents(run_id: int, status: str | None = None, limit: int = 200, offset: int = 0):
    with Session() as db:
        run = _get(db, Run, run_id)
        if not run.archive_id:
            return []
        query = (select(Document).where(Document.archive_id == run.archive_id).order_by(Document.identifier)
                 .limit(max(1, min(limit, 500))).offset(max(0, offset)))
        if status:
            query = query.where(Document.status == status)
        return [{"id": d.identifier, "path": d.path, "type": d.doc_type, "confidence": d.confidence,
                 "summary": d.summary, "status": d.status, "reason": d.reason} for d in db.scalars(query)]


@app.get("/api/runs/{run_id}/report")
def run_report(run_id: int):
    with Session() as db:
        run = _get(db, Run, run_id)
    path = Path(run.report_path) if run.report_path else None
    if not path or not path.is_file():
        raise HTTPException(404, "This run has no report")
    return FileResponse(path, filename=path.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

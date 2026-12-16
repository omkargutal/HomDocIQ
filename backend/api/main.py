"""HTTP API. It only registers work and reads results; the worker does the processing.

No sign-in yet (Microsoft Entra ID comes later), so run it on 127.0.0.1 only.
"""
import io

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select

from backend import config
from backend.archive import onedrive
from backend.database.models import Archive, Document, make_session
from backend.reports.excel import build_report

app = FastAPI(title="HomDocIQ")
Session = make_session()


class NewArchive(BaseModel):
    filename: str


@app.post("/api/archives", status_code=201)
def add_archive(body: NewArchive):
    if onedrive.is_remote(body.filename):
        try:
            info = onedrive.locate(body.filename)
        except onedrive.OneDriveError as exc:
            raise HTTPException(400, str(exc))
        if info["is_folder"] == info["name"].lower().endswith(".zip"):
            raise HTTPException(400, "Not a ZIP file or a folder")
        location = onedrive.PREFIX + "/" + onedrive._remote_path(body.filename)
        with Session() as db:
            archive = db.scalars(select(Archive).where(Archive.location == location)).first()
            if not archive:
                archive = Archive(name=info["name"], location=location, link=info["folder_url"])
                db.add(archive)
                db.commit()
            return {"id": archive.id, "status": archive.status}
    path = (config.ARCHIVE_ROOT / body.filename).resolve()
    is_zip = path.is_file() and path.suffix.lower() == ".zip"
    is_folder = path.is_dir() and path != config.ARCHIVE_ROOT
    if not path.is_relative_to(config.ARCHIVE_ROOT) or not (is_zip or is_folder):
        raise HTTPException(400, "Not a ZIP file or folder inside the archive folder")
    with Session() as db:
        archive = db.scalars(select(Archive).where(Archive.location == str(path))).first()
        if not archive:
            archive = Archive(name=path.name, location=str(path))
            db.add(archive)
            db.commit()
        return {"id": archive.id, "status": archive.status}


@app.get("/api/archives")
def list_archives():
    with Session() as db:
        counts = dict(db.execute(select(Document.archive_id, func.count()).group_by(Document.archive_id)).all())
        return [{"id": a.id, "name": a.name, "status": a.status, "files": counts.get(a.id, 0), "error": a.error}
                for a in db.scalars(select(Archive).order_by(Archive.id))]


@app.get("/api/documents")
def list_documents(status: str | None = None, limit: int = 100, offset: int = 0):
    query = select(Document).order_by(Document.identifier).limit(max(0, min(limit, 500))).offset(max(0, offset))
    if status:
        query = query.where(Document.status == status)
    with Session() as db:
        return [{"id": d.identifier, "path": d.path, "type": d.doc_type, "confidence": d.confidence, "summary": d.summary, "status": d.status, "reason": d.reason}
                for d in db.scalars(query)]


@app.get("/api/report")
def report():
    buf = io.BytesIO()
    build_report(Session, buf)
    return Response(buf.getvalue(), headers={"Content-Disposition": 'attachment; filename="HomDocIQ_report.xlsx"'},
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

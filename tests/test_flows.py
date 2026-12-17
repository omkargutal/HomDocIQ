"""Flows built in the dashboard: validation, step settings, the runner and the API. Made-up files only;
the AI is replaced by a fake."""
import copy
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

from backend import config, flows
from backend.database.models import Archive, Base, Document, Flow, Run, make_session
from backend.extraction.extraction_router import extract
from backend.validation.schema_validator import ClassificationAnswer, DetailsAnswer, FullAnswer
from backend.workers import flow_runner, pipeline
from tests.test_pipeline import CD, LE, make_docx, make_scan, make_zip


def flow(*types, **settings):
    nodes = [{"id": f"n{i}", "type": t, "settings": {**flows.defaults(t), **settings.get(t, {})}}
             for i, t in enumerate(types, 1)]
    return {"nodes": nodes}


FULL = ("zip", "extract", "ocr", "convert", "classify", "fields", "summary", "checks", "report")


def test_default_flow_is_valid_apart_from_its_empty_onedrive_path():
    errors, plan = flows.validate(flows.default_flow())
    assert errors == ["OneDrive: give a ZIP or folder, for example onedrive:/Cases/2026.zip"] and plan is None
    d = flows.default_flow()
    d["nodes"][0]["settings"]["path"] = "onedrive:/Cases/a.zip"
    errors, plan = flows.validate(d)
    assert not errors and plan.ai["summary"] == "server" and plan.ai["fields"] is None
    assert plan.extract["ocr"] and plan.extract["convert"]


@pytest.mark.parametrize("types,message", [
    (("extract", "zip", "report"), "The source must be the first step"),
    (("zip", "onedrive", "extract", "report"), "exactly one source"),
    (("zip", "report"), "needs the Extract text step"),
    (("zip", "extract", "classify", "checks"), "needs the Excel report step"),
    (("zip", "extract", "report", "classify", "checks"), "Excel report must be the last step"),
    (("zip", "extract", "classify", "ocr", "checks", "report"), "Reading steps must come before AI steps"),
    (("zip", "extract", "summary", "checks", "report"), "need the Document type step"),
    (("zip", "extract", "classify", "report"), "need the Checks step"),
    (("zip", "extract", "classify", "checks", "summary", "report"), "Checks must be the last AI step"),
    (("zip", "extract", "extract", "report"), "is in the flow twice"),
])
def test_wrong_flows_are_refused(types, message):
    errors, plan = flows.validate(flow(*types, zip={"path": "a.zip"}))
    assert plan is None and any(message in e for e in errors), errors


def test_bad_settings_are_refused():
    errors, _ = flows.validate(flow("zip", "extract", "report", zip={"path": "a.zip", "every": 0},
                                    extract={"workers": "many"}, report={"file_name": "../x.xlsx"}))
    assert len(errors) == 3
    errors, _ = flows.validate(flow("zip", "extract", "classify", "checks", "report", zip={"path": "a.zip"},
                                    classify={"provider": "someone-else"}))
    assert errors == ["Document type: AI to use: choose one of the options"]
    assert flows.validate({"nodes": [{"type": "rm -rf"}]})[0] == ["Unknown step: rm -rf"]


def test_steps_switch_readers_off():
    scan = make_scan("Loan Estimate\n" + LE, "PNG")
    assert extract("scan.png", scan, {"ocr": False}).status == "unsupported"
    assert "OCR" in extract("scan.png", scan, {"ocr": False}).error
    assert extract("a.rtf", b"{\\rtf1 hello}", {"convert": False}).status == "unsupported"
    assert extract("scan.png", scan, {"ocr_engine": "tesseract"}).method == "tesseract-ocr"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A database and an archive folder of their own, with a fake AI."""
    Session = make_session(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(Session.kw["bind"])
    archives = tmp_path / "archives"
    archives.mkdir()
    monkeypatch.setattr(config, "ARCHIVE_ROOT", archives.resolve())
    monkeypatch.setattr(config, "DATA", tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "extracted").mkdir()
    (tmp_path / "temp").mkdir()
    calls = {"providers": []}

    def classify(text, provider=None):
        calls["providers"].append(provider)
        return ClassificationAnswer(document_type="Closing Disclosure (CD)" if "Disbursement" in text
                                    else "Loan Estimate (LE)", topic="made up", confidence="High",
                                    evidence=["Closing Information", "In 5 Years"])
    monkeypatch.setattr(pipeline, "classify_document", classify)
    monkeypatch.setattr(pipeline, "extract_fields", lambda text, provider=None: {"lender": "Not In Text"})
    monkeypatch.setattr(pipeline, "summarise", lambda text, t, provider=None: "word " * 100)
    monkeypatch.setattr(pipeline, "analyse_document", lambda text, provider=None: FullAnswer(
        **classify(text, provider).model_dump(), fields={"lender": "Not In Text"}, summary="word " * 100))
    monkeypatch.setattr(pipeline, "analyse_details", lambda text, t, provider=None: DetailsAnswer(
        fields={"lender": "Not In Text"}, summary="word " * 100))
    (archives / "case.zip").write_bytes(make_zip({
        "cd.docx": make_docx("Closing Disclosure\n" + CD),
        "le.docx": make_docx("Loan Estimate\n" + LE),
        "scan.png": make_scan("Loan Estimate\n" + LE, "PNG"),
    }))
    return Session, calls


def start(Session, definition, fresh=False):
    with Session() as db:
        f = Flow(name="test", definition=json.dumps(definition))
        db.add(f)
        db.flush()
        r = Run(flow_id=f.id, definition=f.definition, fresh=fresh, log="")
        db.add(r)
        db.commit()
        return r.id


def test_runner_end_to_end(env):
    Session, calls = env
    definition = flow(*FULL, zip={"path": "case.zip", "workers": 1}, extract={"workers": 1},
                      classify={"provider": "local"}, report={"file_name": "cases.xlsx"})
    run_id = start(Session, definition)
    assert flow_runner.execute_run(Session, run_id) == "completed"
    with Session() as db:
        run = db.get(Run, run_id)
        docs = {d.path: d for d in db.query(Document)}
    assert run.read_done == 3 and run.ai_done == run.ai_total == 3
    assert json.loads(run.counts) == {"classified": 3}
    assert set(calls["providers"]) == {"local"}
    assert docs["cd.docx"].doc_type == "Loan documents (Closing Disclosure)"
    wb = openpyxl.load_workbook(run.report_path)
    assert run.report_path.endswith(f"cases-run{run_id}.xlsx") and wb.active.max_row == 4
    assert "Report written" in run.log


def test_runner_without_ocr_or_ai(env):
    Session, calls = env
    run_id = start(Session, flow("zip", "extract", "report", zip={"path": "case.zip"}, extract={"workers": 1}))
    assert flow_runner.execute_run(Session, run_id) == "completed"
    with Session() as db:
        run = db.get(Run, run_id)
    assert json.loads(run.counts) == {"extracted": 2, "needs_review": 1}
    assert calls["providers"] == [] and run.ai_total == 0

    # the same source again with OCR and AI, reading every file again
    definition = flow(*FULL, zip={"path": "case.zip"}, extract={"workers": 1})
    run_id = start(Session, definition, fresh=True)
    assert flow_runner.execute_run(Session, run_id) == "completed"
    with Session() as db:
        assert json.loads(db.get(Run, run_id).counts) == {"classified": 3}
        assert db.query(Archive).count() == 1


def test_runner_stops_and_continues(env, monkeypatch):
    Session, _ = env
    definition = flow(*FULL, zip={"path": "case.zip"}, extract={"workers": 1})
    run_id = start(Session, definition)
    real = pipeline.analyse_with_ai

    def stop_after_first(content, options=None):
        with Session() as db:
            db.get(Run, run_id).status = "stopping"
            db.commit()
        return real(content, options)
    monkeypatch.setattr(pipeline, "analyse_with_ai", stop_after_first)
    monkeypatch.setattr(flow_runner._Tracker, "CHECK_EVERY", 0)
    monkeypatch.setattr(config, "AI_WORKERS", 1)        # one document at a time, so exactly one is done
    assert flow_runner.execute_run(Session, run_id) == "stopped"
    with Session() as db:
        done = db.query(Document).filter(Document.status == "classified").count()
    assert done == 1

    monkeypatch.setattr(pipeline, "analyse_with_ai", real)
    run_id = start(Session, definition)
    assert flow_runner.execute_run(Session, run_id) == "completed"
    with Session() as db:
        assert db.query(Document).filter(Document.status == "classified").count() == 3


def test_runner_reports_a_missing_source(env):
    Session, _ = env
    run_id = start(Session, flow("zip", "extract", "report", zip={"path": "../outside.zip"}))
    assert flow_runner.execute_run(Session, run_id) == "failed"
    with Session() as db:
        assert "inside the data/archives folder" in db.get(Run, run_id).error


def test_api_flow_and_run(env, monkeypatch):
    from backend.api import main
    Session, _ = env
    monkeypatch.setattr(main, "Session", Session)
    client = TestClient(main.app)
    assert "ocr" in client.get("/api/catalog").json()["steps"]
    assert client.get("/api/sources/local").json() == [
        {"name": "case.zip", "type": "zip", "value": "case.zip", "place": "data/archives"}]

    bad = client.post("/api/flows", json={"name": "Bad", "definition": flow("zip", "report")}).json()
    assert bad["errors"] and client.post(f"/api/flows/{bad['id']}/runs", json={}).status_code == 400

    outside = flow("zip", "extract", "report", zip={"path": "../../etc/x.zip"})
    f = client.post("/api/flows", json={"name": "Outside", "definition": outside}).json()
    assert client.post(f"/api/flows/{f['id']}/runs", json={}).status_code == 400

    good = copy.deepcopy(outside)
    good["nodes"][0]["settings"]["path"] = "case.zip"
    f = client.put(f"/api/flows/{f['id']}", json={"name": "Cases", "definition": good}).json()
    assert f["errors"] == [] and f["name"] == "Cases"
    run = client.post(f"/api/flows/{f['id']}/runs", json={}).json()
    assert run["status"] == "queued"
    assert client.post(f"/api/flows/{f['id']}/runs", json={}).status_code == 409
    assert client.delete(f"/api/flows/{f['id']}").status_code == 409

    assert flow_runner.execute_run(Session, run["id"]) == "completed"
    run = client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "completed" and run["has_report"]
    assert len(client.get(f"/api/runs/{run['id']}/documents").json()) == 3
    r = client.get(f"/api/runs/{run['id']}/report")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert client.delete(f"/api/flows/{f['id']}").status_code == 204


def test_folder_from_source_folders(env, tmp_path, monkeypatch):
    """A folder synced by the OneDrive app, outside data/archives, listed in SOURCE_FOLDERS."""
    from backend.api import main
    Session, _ = env
    synced = tmp_path / "OneDrive-Company"
    (synced / "MAPS" / "case1").mkdir(parents=True)
    (synced / "MAPS" / "case1" / "cd.docx").write_bytes(make_docx("Closing Disclosure\n" + CD))
    (tmp_path / "secret").mkdir()
    monkeypatch.setattr(config, "SOURCE_FOLDERS", [synced.resolve()])
    monkeypatch.setattr(main, "Session", Session)
    listed = TestClient(main.app).get("/api/sources/local").json()
    assert {"name": "MAPS", "type": "folder", "value": str((synced / "MAPS").resolve()),
            "place": "OneDrive-Company"} in listed

    run_id = start(Session, flow("folder", "extract", "report", folder={"path": str(synced / "MAPS")},
                                 extract={"workers": 1}))
    assert flow_runner.execute_run(Session, run_id) == "completed"
    with Session() as db:
        assert json.loads(db.get(Run, run_id).counts) == {"extracted": 1}

    run_id = start(Session, flow("folder", "extract", "report", folder={"path": str(tmp_path / "secret")}))
    assert flow_runner.execute_run(Session, run_id) == "failed"


# ---------- connections and step names ----------

def joined(*types, **settings):
    f = flow(*types, **settings)
    f["edges"] = flows.chain_edges(f["nodes"])
    return f


def test_connections_decide_the_order_not_the_list():
    f = joined("zip", "extract", "classify", "checks", "report", zip={"path": "a.zip"})
    f["nodes"].reverse()                       # drawn in any order; the connections say what runs when
    errors, plan = flows.validate(f)
    assert not errors and plan.ai is not None


def test_broken_and_bad_connections_point_at_the_step():
    f = joined("zip", "extract", "report", zip={"path": "a.zip"})
    f["edges"] = [{"from": "n1", "to": "n2"}]           # Extract text -> report removed
    problems, plan = flows.check(f)
    assert plan is None
    marks = {(p["node"], p["message"]) for p in problems}
    assert ("n3", "Excel report is not connected to the step before it") in marks
    assert ("n2", "Extract text is not connected to the step after it") in marks

    f["edges"] = [{"from": "n1", "to": "n2"}, {"from": "n1", "to": "n3"}, {"from": "n2", "to": "n3"}]
    assert any("connects to more than one step" in e for e in flows.validate(f)[0])
    f["edges"] = [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n3"}, {"from": "n3", "to": "n1"}]
    assert any("loop" in e for e in flows.validate(f)[0])
    f["edges"] = [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "zz"}]
    assert any("not in the flow" in e for e in flows.validate(f)[0])


def test_missing_steps_say_which_step_fixes_them():
    problems, _ = flows.check(joined("extract", "classify", zip={}))
    fixes = {p["add"] for p in problems}
    assert {"onedrive", "report", "checks"} <= fixes


def test_step_names():
    f = joined("zip", "extract", "report", zip={"path": "a.zip"})
    f["nodes"][1]["label"] = "Read the files"
    assert not flows.validate(f)[0]
    f["nodes"][1]["label"] = "x" * 61
    assert any("step name" in e for e in flows.validate(f)[0])

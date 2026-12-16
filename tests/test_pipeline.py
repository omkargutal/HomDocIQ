"""All test documents are made up. The AI is replaced by a fake here; see test_local_ai.py."""
import io
import json
import zipfile

import docx
import openpyxl
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.ai.rules import classify
from backend.database.models import Archive, Base, Document, make_session
from backend.extraction.extraction_router import extract
from backend.reports.excel import build_report
from backend.validation import confidence as check
from backend.validation.schema_validator import ClassificationAnswer
from backend.workers import pipeline

CD = ("This form is a statement of final loan terms and closing costs. Compare this document with your "
      "Loan Estimate.\nClosing Information\nDisbursement Date\nSettlement Agent\nBorrower-Paid\n"
      "Calculating Cash to Close\nSummaries of Transactions\nLoan Calculations")
LE = ("Save this Loan Estimate to compare with your Closing Disclosure.\nEstimated Closing Costs includes\n"
      "In 5 Years\nOther Considerations\nBy signing, you are only confirming that you have received this form")


def make_docx(text):
    d = docx.Document()
    for line in text.splitlines():
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_scan(text, fmt="PDF"):
    """A picture of text, like a scanned page."""
    image = Image.new("RGB", (1700, 1100), "white")
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 36)
    ImageDraw.Draw(image).multiline_text((60, 60), text, fill="black", font=font, spacing=14)
    buf = io.BytesIO()
    image.save(buf, fmt)
    return buf.getvalue()


def make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_real_forms():
    assert classify("Closing Disclosure\n" + CD).doc_type == "Closing Disclosure (CD)"
    assert classify("Loan Estimate\n" + LE).doc_type == "Loan Estimate (LE)"


def test_retitled_cd_stays_cd_and_is_flagged():
    result = classify("Loan Estimate\n" + CD)
    assert result.doc_type == "Closing Disclosure (CD)"
    assert not result.firm and "Heading says" in result.reason


@pytest.mark.parametrize("name,fmt", [("scan.pdf", "PDF"), ("scan.png", "PNG"), ("scan.tiff", "TIFF"),
                                      ("scan.gif", "GIF")])
def test_paddleocr_reads_scans(name, fmt):
    result = extract(name, make_scan("Loan Estimate\n" + LE, fmt))
    assert result.status == "ok", result.error
    assert result.method == "paddleocr" and "5 Years" in result.text
    assert result.pages[0]["page"] == 1 and result.metadata["ocr_confidence"] > 0.8


def test_tesseract_takes_over_when_paddleocr_fails(monkeypatch):
    from backend.extraction import ocr_engine

    def broken(*a):
        raise RuntimeError("model missing")
    monkeypatch.setattr(ocr_engine, "_paddle_page", broken)
    result = extract("scan.png", make_scan("Loan Estimate\n" + LE, "PNG"))
    assert result.status == "ok" and result.method == "tesseract-ocr (fallback)"
    assert "In 5 Years" in result.text


def test_saved_web_archive_mht():
    html = "<html><body><h1>Closing Disclosure</h1><p>" + CD.replace("\n", "<br>") + "</p></body></html>"
    mht = ("MIME-Version: 1.0\nContent-Type: multipart/related; boundary=\"B\"\n\n--B\n"
           "Content-Type: text/html; charset=utf-8\nContent-Transfer-Encoding: quoted-printable\n\n"
           + html + "\n--B--\n").encode()
    result = extract("page.mht", mht)
    assert result.status == "ok", result.error
    assert result.method == "mht+unstructured" and "Disbursement Date" in result.text


def test_opendocument_through_libreoffice(tmp_path):
    from backend.extraction.legacy_converter import convert
    source = tmp_path / "a.docx"
    source.write_bytes(make_docx(CD))
    result = extract("a.odt", convert(source, "odt").read_bytes())
    assert result.status == "ok", result.error
    assert result.method.startswith("libreoffice-pdf") and "Disbursement Date" in result.text


def test_unknown_text_file_is_read_and_binary_is_not():
    assert extract("notes.xml", ("<note>" + CD + "</note>").encode()).method == "plain-text"
    assert extract("blob.xyz", bytes(range(256)) * 50).status == "unsupported"


def test_wrong_extension_is_detected():
    assert extract("really_a_picture.pdf", make_scan(CD, "PNG")).detected_type == "png"


def test_old_word_format(tmp_path):
    from backend.extraction.legacy_converter import convert
    source = tmp_path / "a.docx"
    source.write_bytes(make_docx(CD))
    result = extract("a.doc", convert(source, "doc").read_bytes())
    assert result.status == "ok", result.error
    assert "Disbursement Date" in result.text


def test_invented_values_are_removed():
    pages = [{"page": 2, "text": "Loan Amount $250,000. Borrower: Sam Doe"}]
    kept, refs, dropped = check.verify_fields(
        {"loan_amount": "$250,000", "borrower": "Sam Doe", "lender": "Made Up Bank"}, pages)
    assert dropped == ["lender"] and refs["loan_amount"] == [2]
    assert check.unsupported_numbers("The loan is 999,999.", pages[0]["text"]) == ["999,999"]


@pytest.fixture
def Session(tmp_path):
    S = make_session(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(S.kw["bind"])
    return S


@pytest.fixture
def fake_ai(monkeypatch):
    monkeypatch.setattr(pipeline, "classify_document", lambda text: ClassificationAnswer(
        document_type="Closing Disclosure (CD)" if "Disbursement" in text else "Loan Estimate (LE)",
        topic="made up", confidence="High", evidence=["Closing Information", "In 5 Years"]))
    monkeypatch.setattr(pipeline, "extract_fields", lambda text: {"lender": "Not In Text"})
    monkeypatch.setattr(pipeline, "summarise", lambda text, t: "word " * 100)


def test_archive_end_to_end_and_resume(Session, tmp_path, fake_ai, monkeypatch):
    cd = make_docx("Closing Disclosure\n" + CD)
    source = tmp_path / "sample.zip"
    source.write_bytes(make_zip({
        "a/cd.docx": cd,
        "a/copy.docx": cd,
        "a/inner.zip": make_zip({"le.docx": make_docx("Loan Estimate\n" + LE)}),
        "a/retitled.docx": make_docx("Loan Estimate\n" + CD),
        "a/broken.pdf": b"%PDF not really",
        "a/empty.txt": b"",
        "a/=1+1.unknown": b"x",
        "page_files/x.gif": b"x",
    }))
    with Session() as db:
        db.add(Archive(id=1, name="sample.zip", location=str(source)))
        db.commit()

    real_walk = pipeline.walk_source

    def crashing_walk(*a, **k):
        for i, entry in enumerate(real_walk(*a, **k)):
            if i == 2:
                raise RuntimeError("simulated crash")
            yield entry

    monkeypatch.setattr(pipeline, "walk_source", crashing_walk)
    pipeline.process_archive(Session, 1, workers=1)
    with Session() as db:
        assert db.get(Archive, 1).status == "failed"
    monkeypatch.setattr(pipeline, "walk_source", real_walk)
    pipeline.process_archive(Session, 1, workers=2)
    assert pipeline.run_ai(Session) == 3

    with Session() as db:
        docs = {d.path: d for d in db.query(Document)}
        assert db.get(Archive, 1).status == "completed"
    assert len(docs) == 8
    assert (docs["a/cd.docx"].status, docs["a/cd.docx"].confidence) == ("classified", "High")
    assert docs["a/copy.docx"].duplicate_of == docs["a/cd.docx"].identifier
    assert docs["a/inner.zip!/le.docx"].doc_type == "Loan Estimate (LE)"
    assert docs["a/retitled.docx"].status == "needs_review"
    assert docs["a/retitled.docx"].doc_type == "Closing Disclosure (CD)"
    assert json.loads(docs["a/cd.docx"].fields) == {}
    assert docs["a/broken.pdf"].status == "failed"
    assert docs["a/empty.txt"].status == docs["page_files/x.gif"].status == "skipped"

    out = tmp_path / "r.xlsx"
    build_report(Session, out)
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["Document Details"] and wb.active.max_column == 7
    names = [c for c in wb["Document Details"]["B"] if c.value == "=1+1.unknown"]
    assert names and names[0].data_type == "s"


def test_ai_refuses_non_local_server(monkeypatch):
    from backend import config
    from backend.ai import ollama_client
    monkeypatch.setattr(config, "OLLAMA_URL", "http://example.com")
    with pytest.raises(ollama_client.AIError):
        ollama_client.ask("x", "y", ClassificationAnswer)


def test_api_rejects_paths_outside_archive_folder():
    from fastapi.testclient import TestClient

    from backend.api.main import app
    r = TestClient(app).post("/api/archives", json={"filename": "../../etc/x.zip"})
    assert r.status_code == 400


def test_location_is_the_file_path_when_unzipped(tmp_path, monkeypatch):
    from backend.reports.excel import file_location
    monkeypatch.setenv("UNZIPPED_ROOTS", "")
    (tmp_path / "case" / "loan").mkdir(parents=True)
    (tmp_path / "case" / "loan" / "cd.pdf").write_bytes(b"x")
    zip_path = str(tmp_path / "case.zip")
    text, link = file_location(zip_path, "case/loan/cd.pdf")
    assert text == str(tmp_path / "case" / "loan" / "cd.pdf") and link.endswith("/case/loan/cd.pdf")
    text, link = file_location(zip_path, "case/loan/gone.pdf")          # only inside the ZIP
    assert text == "case.zip > case/loan/gone.pdf" and link.endswith("/case/loan")
    text, link = file_location(zip_path, "case/loan/in.zip!/le.docx")   # inside an inner ZIP
    assert text == "case.zip > case/loan/in.zip > le.docx" and link.endswith("/case/loan")

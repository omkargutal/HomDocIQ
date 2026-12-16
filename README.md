# HomDocIQ

Reads ZIP archives or normal folders (on this Mac or in OneDrive) of mortgage and legal documents and produces one Excel report with seven columns (ID, file name, location link, classification, confidence, summary, status).

## Current setup: everything on this Mac (updated 16 December 2026)
We do not have the cloud services yet, so we build and test locally and move to the cloud later.
No document content leaves the computer. ZIPs in OneDrive are read in pieces (Range requests); only the
pieces being processed come down, and they are never stored.

| Layer | Used now |
|---|---|
| Dashboard | Next.js |
| API and worker | Python, FastAPI |
| Database | SQLite (PostgreSQL later) |
| ZIP reading | Python zipfile (local), remotezip + Microsoft Graph (OneDrive) |
| Reading documents | Unstructured first, then fallback readers |
| OCR | PaddleOCR (PP-OCRv5 mobile, English), Tesseract as fallback |
| Old and other formats | LibreOffice (to DOCX or PDF) |
| AI | Company server: qwen3.8-27b (OpenAI-style API); local Qwen 3.5 9B (Ollama) as backup |
| Checking AI output | Pydantic and rules |
| Excel | openpyxl |

## How a file is handled
1. Inventory: every file gets a record. System files are skipped; duplicates are linked.
2. Extraction, a chain of readers:
   - Unstructured: PDF, Word, Excel, Outlook and other emails, web pages, text, CSV.
   - Scans and images (PNG, JPG, TIFF, GIF, WEBP, BMP): PaddleOCR; Tesseract if PaddleOCR fails or finds little.
   - DOC and RTF: LibreOffice to DOCX. PowerPoint, OpenDocument, WordPerfect, Publisher, Visio and
     similar: LibreOffice to PDF, then read as a PDF.
   - Saved web archives (.mht/.mhtml): the page inside is read as HTML.
   - Unknown files that are plain text (XML, JSON, logs): read as text.
   - If the first reader fails or finds no text: Word/Excel go to PDF and are read again; web pages are
     read with the tags stripped.
3. AI, three separate calls: type and topic, mortgage fields, summary.
4. Checks: field values not found in the text are removed; page numbers are found by code;
   rules and AI are compared; doubtful rows become "needs_review".

Confidence: **High** = rules and AI agree. **Medium** = AI only, with evidence found in the text.
**Low** = needs review.

## Limits
- Long PDFs: only the first 9 pages and the last are read.
- The model gets about 12,000 characters; longer text is cut and noted in "Reason".
- OCR is English only.
- Files with no reader at all (for example videos, CAD files) are marked "failed" with the reason.
- A value or summary can still be wrong even when it passes the checks. Accuracy is not yet measured.

## Roadmap
| Phase | Status |
|---|---|
| 1. ZIP processing and dashboard | Built |
| 2. Unstructured extraction | Built |
| 3. OCR and old formats | Built |
| 4. Qwen classification | Built, accuracy not measured |
| 5. Fields and summaries | Built, accuracy not measured |
| 6. Human review and correction | Not built |
| 7. Excel accuracy and validation | Report built; needs files labelled by a person |
| 8. OneDrive reading | Built; needs the one-time Microsoft sign-in |
| 9. Cloud | Later |

## Moving to the cloud later
Azure or AWS is not decided. The parts to swap: `ollama_client.py` (AI), `ocr_engine.py` (OCR),
`DATABASE_URL` (database) and the worker loop (queue).
`ollama_client.py` refuses non-local servers on purpose; change that only with permission.

## Run
Needs: Python 3.12, Node, Ollama with `qwen3.5:9b`, `brew install tesseract poppler`, LibreOffice.
Once: `.venv/bin/python -m backend.extraction.ocr_engine setup` downloads the PaddleOCR models (12 MB).
```sh
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest -q
RUN_AI_TESTS=1 .venv/bin/python -m pytest tests/test_local_ai.py -s

.venv/bin/python -m backend.cli file.zip data/reports/report.xlsx --every 230 --limit 30   # pilot
.venv/bin/python -m backend.cli file.zip data/reports/report.xlsx                          # full

# dashboard, each in its own terminal; put ZIPs in data/archives
.venv/bin/alembic upgrade head      # only for a new, empty database
.venv/bin/uvicorn backend.api.main:app --host 127.0.0.1
.venv/bin/python -m backend.workers.run
cd frontend && npm install && npm run dev
```
## AI: company server and local model
Set in `.env` (never committed): `AI_PROVIDER` (auto | server | local), `AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL`.
`auto` sends each call to the company server and uses the local model if the server fails; after 3
failures the server is paused for 5 minutes. The report's reason says which model answered.
Approved 16 Dec 2026: document text may go to the company's own server. The server only offers plain
http on a public address, so `AI_ALLOW_HTTP=<server address>` in `.env` allows that one host: **document text and the
key travel unencrypted.** Remove that line once the server has https. Any other plain-http public address
is refused.

## Folders
The source can be a ZIP or a normal folder, with all its subfolders:
```sh
.venv/bin/python -m backend.cli "/path/to/folder" data/reports/report.xlsx
.venv/bin/python -m backend.cli "onedrive:/Cases" data/reports/report.xlsx    # after the sign-in below
```
ZIPs found inside a folder are opened too. Symlinks are not followed. A OneDrive folder is downloaded
one file at a time, into memory.

## Reading ZIPs from OneDrive
One-time setup, done by the OneDrive owner:
1. Go to https://entra.microsoft.com > App registrations > New registration. Name: HomDocIQ.
   Supported accounts: "Personal Microsoft accounts only". Redirect URI: leave empty. Register.
2. Authentication > "Allow public client flows" = Yes. Save.
3. API permissions > Add > Microsoft Graph > Delegated > `Files.Read`. Add.
4. Copy the "Application (client) ID" into `.env`: `ONEDRIVE_CLIENT_ID=<id>`.
5. `.venv/bin/python -m backend.archive.onedrive login` and follow the code shown.
   The sign-in token is saved in `data/onedrive_token.json` (owner-only file, never committed).

Then:
```sh
.venv/bin/python -m backend.archive.onedrive list                       # ZIPs in the OneDrive root
.venv/bin/python -m backend.cli "onedrive:/A - MORTGAGE MAPS.zip" data/reports/maps.xlsx
```
A path in the Mac's synced OneDrive folder also works with `--onedrive`. The download link OneDrive gives
lasts about an hour; a new one is fetched when it expires, and network drops are retried. A stopped run
resumes where it left off. In the report, Location links open the OneDrive folder holding the ZIP.

The API has no sign-in yet. `data/` holds client information, including extracted text, and is not committed.

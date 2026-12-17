# HomDocIQ

HomDocIQ reads mortgage and legal documents **straight from OneDrive** and makes an **Excel report**.

You point it at a ZIP file or folder in OneDrive. It reads every document inside and tells you:
- what kind of document it is (for example "Loan Estimate")
- how sure it is (High, Medium or Low)
- a short summary

It does not download the whole ZIP. It only fetches the parts it is reading, keeps them in memory, and never saves them to disk.

It works on **Mac** and **Windows**.

> [!IMPORTANT]
> The `data/` folder and the `.env` file contain private client information and passwords.
> **Never upload them to GitHub.** Git is already set up to ignore them.

---

## 1. Install the tools

These tools read the documents (PDFs, scans, old Word files).

<details open>
<summary><b>Mac</b></summary>

Open **Terminal** and run:

```sh
brew install python@3.12 uv node tesseract poppler
brew install --cask libreoffice
```
</details>

<details>
<summary><b>Windows</b></summary>

Open **PowerShell** and run:

```powershell
winget install Python.Python.3.12 astral-sh.uv OpenJS.NodeJS.LTS
winget install TheDocumentFoundation.LibreOffice UB-Mannheim.TesseractOCR
```

Then:
1. Download **Poppler** from https://github.com/oschwartz10612/poppler-windows/releases and unzip it, for example to `C:\poppler`.
2. Add these folders to your **PATH** (search Windows for "Edit the system environment variables"):
   - `C:\Program Files\LibreOffice\program`
   - `C:\Program Files\Tesseract-OCR`
   - `C:\poppler\Library\bin`
3. Close PowerShell and open it again.
</details>

## 2. Download the project

```sh
git clone https://github.com/omkargutal/HomDocIQ.git
cd HomDocIQ
uv venv -p 3.12 .venv
```

Turn on the project's Python:

| Mac | Windows |
|---|---|
| `source .venv/bin/activate` | `.venv\Scripts\activate` |

> On Windows, if you get a "running scripts is disabled" error, run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` and try again.

Then install everything else:

```sh
uv pip install -r requirements.txt
python -m backend.extraction.ocr_engine setup
```

> **Every time** you open a new terminal, go to the `HomDocIQ` folder and turn on the project's Python again (the `activate` command above).

## 3. Fill in the settings

Copy the settings file:

| Mac | Windows |
|---|---|
| `cp .env.example .env` | `copy .env.example .env` |

Open `.env` and fill in these lines. **Ask the project owner for the values.** Do not share them in chat, email or GitHub.

```ini
ONEDRIVE_CLIENT_ID=...
ONEDRIVE_AUTHORITY=https://login.microsoftonline.com/organizations

AI_PROVIDER=server
AI_BASE_URL=...
AI_API_KEY=...
AI_MODEL=...
AI_ALLOW_HTTP=...
```

> [!CAUTION]
> The company AI server does not use a secure connection yet. With `AI_ALLOW_HTTP` set,
> document text and the password are sent **without encryption**. Remove that line when the server
> supports https.

## 4. Sign in to OneDrive

```sh
python -m backend.archive.onedrive login
```

It shows a code and a web address. Open the address, enter the code, and sign in with your **work** account
(for example name@company.com). Then check it:

```sh
python -m backend.archive.onedrive status
```

It should say `work OneDrive`. If it says an admin must approve HomDocIQ, send your IT admin
[docs/onedrive-work-accounts.md](docs/onedrive-work-accounts.md).

To see the ZIP files in your OneDrive:

```sh
python -m backend.archive.onedrive list
```

Paths start at the top of your OneDrive: the folder **My files > A - MORTGAGE MAPS** is `onedrive:/A - MORTGAGE MAPS`.

## 5. Run it

```sh
python -m backend.cli "onedrive:/Your File.zip" data/reports/report.xlsx
```

A OneDrive folder works too:

```sh
python -m backend.cli "onedrive:/Cases" data/reports/report.xlsx
```

When it finishes, open `data/reports/report.xlsx` in Excel.

### Useful extras

| Add this | What it does |
|---|---|
| `--every 230 --limit 30` | Quick test: only looks at a few files |
| `--no-ai` | Skips the AI. Faster, but no type or summary |

Example quick test:

```sh
python -m backend.cli "onedrive:/Your File.zip" data/reports/test.xlsx --every 230 --limit 30
```

If a run stops (for example the internet drops), run the same command again. It continues where it stopped.
Files the AI server did not answer for are tried again too.

### Big archives (many GB)

HomDocIQ works on several files at once, and the AI starts on the first documents while the rest are still
being downloaded and read:

| Step | At once | Setting in `.env` |
|---|---|---|
| Download from OneDrive | 8 files | `DOWNLOAD_WORKERS` |
| Read text and OCR scans | up to 6 files | `EXTRACT_WORKERS` |
| AI (type, details, summary) | 8 documents | `AI_WORKERS`, `AI_CONCURRENCY` |

The AI server is the slowest part, so the speed mostly depends on it. Each document takes 2 AI calls:
one for the type, and one for the details and summary.

- Leave the Mac plugged in and stop it from sleeping during a long run: `caffeinate -i python -m backend.cli ...`
- Make sure the disk has free space. The text of every document is kept in `data/extracted` (small),
  and ZIPs found inside the ZIP are unpacked to `data/temp` one at a time.
- Try a quick test first (`--every 230 --limit 30`). It only downloads the files it looks at.

### Files on your computer

You can also use a ZIP or folder on your computer. Just give its path instead of `onedrive:/...`:

```sh
python -m backend.cli "path/to/your.zip" data/reports/report.xlsx
```

---

## The report

One row per file:

| Column | Meaning |
|---|---|
| ID | A number for the file |
| File name | The file's name |
| Location | Where the file is (click to open the OneDrive folder) |
| Document classification | What kind of document it is |
| Confidence score | How sure the tool is |
| Summary | A short description |
| Status | "Classified" (done), "Needs review", or "Failed" |

**Confidence score:**
- **High:** two checks agree. Usually right.
- **Medium:** only the AI was sure.
- **Low:** a person should check it.

---

## Good to know

- Long PDFs: only the first 9 pages and the last page are read.
- Scanned documents: English only.
- Videos, drawings and other non-document files are marked "Failed".
- The AI can make mistakes. Always check "Low" rows, and check others when it matters.
- The OneDrive sign-in is saved in `data/onedrive_token.json`. Never share this file.

## Check that it works

```sh
python -m pytest -q
```

---

## Optional extras

<details>
<summary><b>Backup AI on your own computer (Ollama)</b></summary>

Only needed if you want HomDocIQ to keep working when the company AI server is down,
or to run with no internet AI at all.

1. Install Ollama: `brew install ollama` (Mac) or `winget install Ollama.Ollama` (Windows).
2. Download the model (about 7.6 GB): `ollama pull qwen3.5:9b`
3. In `.env`, set `AI_PROVIDER=auto` (company server first, Ollama if it fails)
   or `AI_PROVIDER=local` (Ollama only, nothing leaves your computer).
4. Keep the Ollama app open while HomDocIQ runs.
</details>

<details open>
<summary><b>Dashboard: build and run flows in the browser</b></summary>

The dashboard is a flow editor. You connect steps (OneDrive or ZIP source → read text → OCR →
AI → checks → Excel report), choose each step's settings, press **Run flow**, and watch each step
light up as it works. Flows are saved, so the team can run the same one again on the next batch.

Open **3 terminal windows** in the project folder and turn on the project's Python in each.

Window 1 (API):
```sh
uvicorn backend.api.main:app --host 127.0.0.1
```

Window 2 (worker, which does the processing):
```sh
python -m backend.workers.run
```

Window 3 (dashboard):
```sh
cd frontend
npm install
npm run dev
```

Go to **http://127.0.0.1:3000**.

- **Steps** (left): click one to add it. Click a **+** in the flow first to choose where it goes.
- **Settings** (right): click a step in the flow to change its settings.
- The box above the flow lists anything that must be fixed before the flow can run.
- **Read every file again**: tick it to redo files an earlier run already did (for example after turning on OCR).
- **Stop** finishes the file being worked on, then stops. Run again to continue where it stopped.
- When a run finishes, its files are listed below the flow, and **Download** gives the Excel report
  (also saved in `data/reports/`).

ZIPs and folders on this computer must be inside `data/archives/`, or inside a folder listed in
`SOURCE_FOLDERS` in `.env`. To read a work OneDrive that the OneDrive app syncs to this computer, set
for example `SOURCE_FOLDERS=/Users/you/Library/CloudStorage/OneDrive-CompanyName` (on Windows,
`SOURCE_FOLDERS=C:\Users\you\OneDrive - CompanyName`), restart the API and worker, and pick the folder
in the **Folder** step. Files that are only online are downloaded by the OneDrive app as they are read.
The dashboard has no login yet, so only use it on your own computer.
</details>

<details>
<summary><b>Creating and approving the OneDrive app (IT admins)</b></summary>

The `ONEDRIVE_CLIENT_ID` comes from an app registered once in SCIKIQ's Microsoft Entra. Each
organization whose OneDrive is read (including clients) has its IT admin approve it once.
The steps for both are in [docs/onedrive-work-accounts.md](docs/onedrive-work-accounts.md).

A personal Microsoft account (not a company one) needs an app registered for personal accounts, and
`ONEDRIVE_AUTHORITY=https://login.microsoftonline.com/consumers` in `.env`.
</details>

---

## For developers

**Folders:**
```
backend/     Python code (OneDrive, reading files, AI, report)
frontend/    Dashboard (Next.js)
tests/       Tests
data/        Your files and reports (never uploaded)
```

**Making a change:**
1. Make a new branch: `git checkout -b your-name/what-you-changed`
2. Make the change and run the tests.
3. Run `git status` and make sure no client files or `.env` are listed.
4. Push and open a pull request.

**Never commit real client documents, reports, passwords or tokens.**
If it happens by mistake, tell the project owner right away.

**What's done and what's next:**

| Part | Status |
|---|---|
| Reading from OneDrive | Done |
| Reading ZIPs and folders on the computer | Done |
| Reading scans and old file types | Done |
| AI document type and summary | Done (accuracy not measured yet) |
| Flow editor in the dashboard | Done |
| Fixing mistakes in the dashboard | Not started |
| Moving to the cloud | Later |

## Document classification list

Every document is named `Group (Type)` in the report's "Document classification" column, for example
`Loan documents (Note)` or `Attorney correspondence (Legal Services Letter)`. The list is
`backend/ai/taxonomy.json`: group names stay fixed, the type in brackets comes from the list first.
Edit the file to add a type or a rule (a rule needs `where`, `min_hits`, `patterns` and a `sample`), then
run `python -m backend.ai.taxonomy check`; the app refuses to start on a mistake and says which one.
When the AI meets a document that fits no listed type it suggests a new type under the closest group; it
is shown in the report, the document goes to Needs Review, and the suggestion is counted in
`data/new_document_types.jsonl` (`python -m backend.ai.taxonomy new`) so it can be added to the list.
Documents with text always get an AI summary. Reports for older runs show their saved names in the new form.

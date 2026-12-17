import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if (ROOT / ".env").is_file():   # KEY=value lines; real environment variables win
    for _line in (ROOT / ".env").read_text().splitlines():
        _k, _, _v = _line.partition("=")
        if _k.strip() and not _k.lstrip().startswith("#") and _v:
            os.environ.setdefault(_k.strip(), _v.strip().strip('"'))
DATA = ROOT / "data"
for _d in ("archives", "temp", "extracted", "reports", "database"):
    (DATA / _d).mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA / 'database' / 'homdociq.db'}")
# The API may only register ZIP files inside this folder.
ARCHIVE_ROOT = Path(os.getenv("ARCHIVE_ROOT", DATA / "archives")).resolve()
# More folders whose ZIPs and subfolders the dashboard may read, for example the folder where the
# OneDrive app syncs a work OneDrive. Separate several with ":" (Mac) or ";" (Windows).
SOURCE_FOLDERS = [Path(p.strip()).expanduser().resolve()
                  for p in os.getenv("SOURCE_FOLDERS", "").split(os.pathsep) if p.strip()]

MAX_FILE_BYTES = 300 * 1024 * 1024
MAX_NESTED_ZIP_BYTES = 2 * 1024 * 1024 * 1024
MAX_NESTING = 4

MAX_PAGES = int(os.getenv("MAX_PAGES", "10"))        # long PDFs and scans: first 9 pages and the last
# Parallel work. Reading text and OCR use CPU (worker processes); downloading and the AI wait on the
# network (threads). The AI server answered fastest overall with 8 requests at once (measured 17 Dec 2026:
# 1 call/s at 8, no gain beyond), so AI_CONCURRENCY caps calls in flight from this computer.
EXTRACT_WORKERS = int(os.getenv("EXTRACT_WORKERS", str(max(2, min(6, (os.cpu_count() or 4) - 4)))))
DOWNLOAD_WORKERS = int(os.getenv("DOWNLOAD_WORKERS", "8"))        # files fetched from OneDrive at once
PREFETCH_MB = int(os.getenv("PREFETCH_MB", "1024"))              # most file data held while waiting to be read
AI_WORKERS = int(os.getenv("AI_WORKERS", "8"))                    # documents given to the AI at once
AI_CONCURRENCY = int(os.getenv("AI_CONCURRENCY", "8"))            # AI calls in flight at once
AI_TIMEOUT = float(os.getenv("AI_TIMEOUT", "120"))                # seconds for one AI call
AI_RETRIES = int(os.getenv("AI_RETRIES", "3"))                    # tries per call when the server drops or is busy
# AI calls per document: 2 = type, then details and summary together (default); 1 = all in one call
# (fastest, slightly less accurate types); 3 = one per step. See backend/ai/analysis.py.
AI_CALLS = int(os.getenv("AI_CALLS", "2"))
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
AI_CONTEXT = 8192
AI_MAX_CHARS = int(os.getenv("AI_MAX_CHARS", "12000"))  # text given to the model per document

# Company AI server (OpenAI-style API), used alongside the local model. Set in .env, never in code.
AI_PROVIDER = os.getenv("AI_PROVIDER", "auto")      # auto: server when set up, else local | server | local
AI_BASE_URL = os.getenv("AI_BASE_URL", "").rstrip("/")
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "")
# Hosts allowed over plain (unencrypted) http although public. Approved by the user on 16 Dec 2026 for
# the company server only, knowing document text and the key are then sent unencrypted.
AI_ALLOW_HTTP = {h.strip() for h in os.getenv("AI_ALLOW_HTTP", "").split(",") if h.strip()}

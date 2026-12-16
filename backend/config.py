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

MAX_FILE_BYTES = 300 * 1024 * 1024
MAX_NESTED_ZIP_BYTES = 2 * 1024 * 1024 * 1024
MAX_NESTING = 4

MAX_PAGES = int(os.getenv("MAX_PAGES", "10"))        # long PDFs: first 9 pages and the last
EXTRACT_WORKERS = int(os.getenv("EXTRACT_WORKERS", "3"))
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
AI_CONTEXT = 8192
AI_MAX_CHARS = int(os.getenv("AI_MAX_CHARS", "12000"))  # text given to the model per document

# Company AI server (OpenAI-style API), used alongside the local model. Set in .env, never in code.
AI_PROVIDER = os.getenv("AI_PROVIDER", "auto")      # auto: server first, local if it fails | server | local
AI_BASE_URL = os.getenv("AI_BASE_URL", "").rstrip("/")
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "")
# Hosts allowed over plain (unencrypted) http although public. Approved by the user on 16 Dec 2026 for
# the company server only, knowing document text and the key are then sent unencrypted.
AI_ALLOW_HTTP = {h.strip() for h in os.getenv("AI_ALLOW_HTTP", "").split(",") if h.strip()}

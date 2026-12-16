"""Convert old formats with LibreOffice on this computer."""
import shutil
import subprocess
from pathlib import Path

SOFFICE = shutil.which("soffice") or "/Applications/LibreOffice.app/Contents/MacOS/soffice"


def convert(source: Path, target_format: str) -> Path:
    profile = source.parent / "lo-profile"   # own profile, so parallel runs do not clash
    subprocess.run([SOFFICE, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--convert-to",
                    target_format, "--outdir", str(source.parent), str(source)],
                   check=True, capture_output=True, timeout=180)
    target = source.with_suffix(f".{target_format}")
    if not target.is_file():
        raise RuntimeError("LibreOffice conversion produced no file")
    return target

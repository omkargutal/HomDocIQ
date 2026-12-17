"""Excel report, built from the database."""
import os
from pathlib import Path, PurePosixPath

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import select

from backend import config
from backend.ai import taxonomy
from backend.database.models import Archive, Document


def _sheet(wb, title, header, rows, widths):
    ws = wb.create_sheet(title)
    ws.append(header)
    for row in rows:
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in row])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # a file name starting with "=" must not become a formula
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
        cell.alignment = Alignment(vertical="top")
    for i, width in enumerate(widths):
        ws.column_dimensions[get_column_letter(i + 1)].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


STATUS_TEXT = {"classified": "Classified", "needs_review": "Needs review", "duplicate": "Duplicate",
               "skipped": "Skipped", "failed": "Failed", "extracted": "Extracted (AI not run yet)"}


def _roots(archive_location: str) -> list[Path]:
    """Folders where an unzipped copy of the archive may be: next to the ZIP, then UNZIPPED_ROOTS."""
    roots = []
    if archive_location.startswith("onedrive:"):
        from backend.archive.onedrive import LOCAL_SYNC
        roots.append((LOCAL_SYNC / archive_location[len("onedrive:"):].strip("/")).parent)
    else:
        roots.append(Path(archive_location).resolve().parent)
    roots += [Path(r).expanduser() for r in os.getenv("UNZIPPED_ROOTS", str(config.ROOT.parent)).split(os.pathsep) if r]
    return list(dict.fromkeys(roots))


def file_location(archive_location: str, inner_path: str, web_folder: str | None = None) -> tuple[str, str]:
    """(text, link) for the Location column.

    When an unzipped copy of the file is on this computer, both are the file's own full path, so a
    click opens the file. A file that exists only inside a ZIP cannot be opened by a link: then the
    text is "<ZIP> > <path inside>" and the link opens the nearest real folder (or the OneDrive
    folder holding the ZIP).
    """
    remote = archive_location.startswith("onedrive:")
    if remote:
        from backend.archive.onedrive import LOCAL_SYNC
        local = LOCAL_SYNC / archive_location[len("onedrive:"):].strip("/")
    else:
        local = Path(archive_location).resolve()
    if local.is_dir() or (remote and not archive_location.lower().endswith(".zip")):
        return _folder_location(archive_location, local, inner_path, web_folder)
    outer = inner_path.split("!")[0]                       # stop at a ZIP inside the ZIP
    parts = [p for p in PurePosixPath(outer).parts if p not in ("", ".", "..")]
    roots = _roots(archive_location)
    if "!" not in inner_path:
        for root in roots:
            target = root.joinpath(*parts)
            if target.is_file():
                return str(target), target.as_uri()
    zip_name = PurePosixPath(archive_location).name
    text = f"{zip_name} > {inner_path.replace('!/', ' > ')}"
    if web_folder:
        return text, web_folder
    for n in range(len(parts) - 1, -1, -1):
        for root in roots:
            target = root.joinpath(*parts[:n])
            if target.is_dir() and (n or root == roots[0]):
                return text, target.as_uri()
    return text, roots[0].as_uri()


def _folder_location(archive_location: str, folder: Path, inner_path: str,
                     web_folder: str | None) -> tuple[str, str]:
    """A file in a normal folder: its own path and link. A synced OneDrive folder counts, even
    when the file is online only."""
    outer, *inside = inner_path.split("!/")
    parts = [p for p in PurePosixPath(outer).parts if p not in ("", ".", "..", "/")]
    target = folder.joinpath(*parts)
    if target.is_file():
        if not inside:
            return str(target), target.as_uri()
        return " > ".join([str(target), *inside]), target.parent.as_uri()
    text = " > ".join([f"{archive_location.rstrip('/')}/{outer}", *inside])
    return text, web_folder or (folder.as_uri() if folder.is_dir() else target.parent.as_uri())


def build_report(Session, target, archive_ids: list[int] | None = None) -> None:
    """One sheet, seven columns: ID, File name, Location, Document classification,
    Confidence score, Summary, Status. archive_ids: only those archives' files (default all)."""
    with Session() as db:
        archives = {a.id: a for a in db.scalars(select(Archive))}
        query = select(Document).order_by(Document.identifier)
        if archive_ids is not None:
            query = query.where(Document.archive_id.in_(archive_ids))
        docs = list(db.scalars(query))
        by_id = {d.identifier: d for d in docs}
        firsts = {d.duplicate_of for d in docs if d.duplicate_of and d.duplicate_of not in by_id}
        if firsts:      # a duplicate of a file from another source shows that file's results
            by_id.update({d.identifier: d for d in db.scalars(select(Document).where(Document.identifier.in_(firsts)))})
    wb = Workbook()
    wb.remove(wb.active)

    places = {d.identifier: file_location(archives[d.archive_id].location, d.path,
                                          archives[d.archive_id].link) for d in docs}

    def row(d):
        src = by_id.get(d.duplicate_of, d)  # a duplicate shows the results of the first copy
        return [d.identifier, PurePosixPath(d.path).name, places[d.identifier][0],
                taxonomy.display_label(src.doc_type), src.confidence or "", src.summary or "Not generated",
                STATUS_TEXT.get(d.status, d.status)]

    _sheet(wb, "Document Details",
           ["ID", "File name", "Location", "Document classification", "Confidence score", "Summary", "Status"],
           (row(d) for d in docs), [14, 36, 60, 44, 12, 80, 16])
    ws = wb["Document Details"]
    for r, d in enumerate(docs, start=2):
        cell = ws.cell(row=r, column=3)
        cell.hyperlink = places[d.identifier][1]
        cell.font = Font(color="0563C1", underline="single")
    for r in ws.iter_rows(min_row=2, min_col=6, max_col=6):
        r[0].alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(target)

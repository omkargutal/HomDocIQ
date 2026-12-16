"""Native (non-OCR) reading with Unstructured."""
from pathlib import Path


def partition_native(path: Path, kind: str):
    if kind == "pdf":
        from unstructured.partition.pdf import partition_pdf
        return partition_pdf(filename=str(path), strategy="fast")
    if kind == "docx":
        from unstructured.partition.docx import partition_docx
        return partition_docx(filename=str(path))
    if kind in ("xlsx", "xls"):
        from unstructured.partition.xlsx import partition_xlsx
        return partition_xlsx(filename=str(path))
    if kind == "msg":
        from unstructured.partition.msg import partition_msg
        return partition_msg(filename=str(path), process_attachments=False)
    if kind == "eml":
        from unstructured.partition.email import partition_email
        return partition_email(filename=str(path), process_attachments=False)
    if kind in ("htm", "html"):
        from unstructured.partition.html import partition_html
        return partition_html(filename=str(path))
    from unstructured.partition.text import partition_text
    return partition_text(filename=str(path))

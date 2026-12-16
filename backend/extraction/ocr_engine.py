"""Local OCR: PaddleOCR first, Tesseract as the fallback.

Pages are turned into images on this Mac (poppler for PDFs, Pillow for images) and read here;
nothing is sent anywhere. PaddleOCR's two small English models (about 12 MB) are downloaded
once with  python -m backend.extraction.ocr_engine setup  and then used offline.
"""
import os
import re
from pathlib import Path
from types import SimpleNamespace

from backend import config

ENGINE = os.getenv("OCR_ENGINE", "paddle")          # paddle | tesseract
DPI = 200
_paddle = None


class Line:
    """The small part of an Unstructured element the router uses."""
    category = "Text"

    def __init__(self, text: str, page: int):
        self.text = text
        self.metadata = SimpleNamespace(page_number=page)

    def __str__(self):
        return self.text


def _paddle_engine():
    global _paddle
    if _paddle is None:
        from paddleocr import PaddleOCR
        _paddle = PaddleOCR(text_detection_model_name="PP-OCRv5_mobile_det",
                            text_recognition_model_name="en_PP-OCRv5_mobile_rec",
                            use_doc_orientation_classify=False, use_doc_unwarping=False,
                            use_textline_orientation=False, cpu_threads=int(os.getenv("OCR_THREADS", "2")))
    return _paddle


def _letters(lines) -> int:
    return sum(len(re.sub(r"\W", "", str(x))) for x in lines)


def _paddle_page(png: Path, number: int):
    lines, scores = [], []
    for res in _paddle_engine().predict(str(png)):
        lines += [Line(t, number) for t in res["rec_texts"] if t.strip()]
        scores += list(res["rec_scores"])
    return lines, scores


def _tesseract_page(png: Path, number: int):
    from unstructured.partition.image import partition_image
    elements = partition_image(filename=str(png), strategy="ocr_only", languages=["eng"])
    for element in elements:
        element.metadata.page_number = number
    return elements


def _read_pages(pngs: list[tuple[Path, int]]):
    """Returns (elements, method, average PaddleOCR confidence or None)."""
    if ENGINE == "paddle":
        try:
            lines, scores = [], []
            for png, number in pngs:
                page_lines, page_scores = _paddle_page(png, number)
                lines += page_lines
                scores += page_scores
            if _letters(lines) >= 100:
                return lines, "paddleocr", round(sum(scores) / len(scores), 3) if scores else None
        except Exception:
            pass          # fall through to Tesseract
    elements = [e for png, number in pngs for e in _tesseract_page(png, number)]
    return elements, ("tesseract-ocr" if ENGINE == "tesseract" else "tesseract-ocr (fallback)"), None


def ocr_pdf(path: Path):
    from pdf2image import convert_from_path

    pngs = []
    for number, image in enumerate(convert_from_path(str(path), dpi=DPI), 1):
        png = path.parent / f"ocr-page{number}.png"
        image.convert("RGB").save(png)
        pngs.append((png, number))
    return _read_pages(pngs)


def ocr_image(path: Path):
    """Images and multi-page TIFF/GIF; at most MAX_PAGES frames."""
    from PIL import Image, ImageSequence

    pngs = []
    with Image.open(path) as image:
        for number, frame in enumerate(ImageSequence.Iterator(image), 1):
            if number > config.MAX_PAGES:
                break
            png = path.parent / f"page{number}.png"
            frame.convert("RGB").save(png)
            pngs.append((png, number))
    return _read_pages(pngs)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["setup"]:
        os.environ.pop("HF_HUB_OFFLINE", None)       # the one time models may be downloaded
        _paddle_engine()
        print("PaddleOCR models are ready in ~/.paddlex")

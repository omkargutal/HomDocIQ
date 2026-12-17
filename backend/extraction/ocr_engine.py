"""OCR: PaddleOCR first, Tesseract as the fallback; or the company server's Qwen.

Pages are turned into images on this Mac (poppler for PDFs, Pillow for images). With paddle or
tesseract they are read here and nothing is sent anywhere. PaddleOCR's two small English models
(about 12 MB) are downloaded once with  python -m backend.extraction.ocr_engine setup  and then
used offline.

OCR_ENGINE=qwen sends each page image to the company AI server (the same one that gets the
document text) and reads it with Qwen: about 6 s a page there against about 19 s for PaddleOCR on
this Mac, and better on poor scans and handwriting. It shares the server with the AI steps, so on a
large archive it slows them down; PaddleOCR on this Mac costs the server nothing. If the server
fails a page, PaddleOCR reads the scan instead (when the fallback is on).
"""
import os
import re
from pathlib import Path
from types import SimpleNamespace

from backend import config

ENGINE = os.getenv("OCR_ENGINE", "paddle")          # paddle | tesseract | qwen
QWEN_PAGES_AT_ONCE = 4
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


def _qwen_pages(pngs: list[tuple[Path, int]]):
    from concurrent.futures import ThreadPoolExecutor

    from backend.ai import llm

    with ThreadPoolExecutor(QWEN_PAGES_AT_ONCE) as pool:
        texts = list(pool.map(lambda page: llm.read_image(page[0].read_bytes()), pngs))
    lines = [Line(t, number) for text, (_, number) in zip(texts, pngs) for t in text.splitlines() if t.strip()]
    if _letters(lines) < 20:
        raise ValueError("Qwen found almost no text")
    return lines


def _read_pages(pngs: list[tuple[Path, int]], engine: str | None = None, fallback: bool = True):
    """Returns (elements, method, average PaddleOCR confidence or None).

    engine: paddle or tesseract (default OCR_ENGINE). fallback: let Tesseract take over when PaddleOCR
    fails or finds little."""
    engine = engine or ENGINE
    if engine == "qwen":
        try:
            return _qwen_pages(pngs), "qwen-ocr", None
        except Exception:
            if not fallback:
                raise
            engine = "paddle"
    if engine == "paddle":
        lines, scores = [], []
        try:
            for png, number in pngs:
                page_lines, page_scores = _paddle_page(png, number)
                lines += page_lines
                scores += page_scores
        except Exception:
            if not fallback:
                raise
        score = round(sum(scores) / len(scores), 3) if scores else None
        if _letters(lines) >= 100 or not fallback:
            return lines, "paddleocr", score
    elements = [e for png, number in pngs for e in _tesseract_page(png, number)]
    return elements, ("tesseract-ocr" if engine == "tesseract" else "tesseract-ocr (fallback)"), None


def ocr_pdf(path: Path, engine: str | None = None, fallback: bool = True):
    from pdf2image import convert_from_path

    pngs = []
    for number, image in enumerate(convert_from_path(str(path), dpi=DPI), 1):
        png = path.parent / f"ocr-page{number}.png"
        image.convert("RGB").save(png)
        pngs.append((png, number))
    return _read_pages(pngs, engine, fallback)


def ocr_image(path: Path, engine: str | None = None, fallback: bool = True, max_pages: int = 0):
    """Images and multi-page TIFF/GIF; at most max_pages (default MAX_PAGES) frames."""
    from PIL import Image, ImageSequence

    pngs = []
    with Image.open(path) as image:
        for number, frame in enumerate(ImageSequence.Iterator(image), 1):
            if number > (max_pages or config.MAX_PAGES):
                break
            png = path.parent / f"page{number}.png"
            frame.convert("RGB").save(png)
            pngs.append((png, number))
    return _read_pages(pngs, engine, fallback)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["setup"]:
        os.environ.pop("HF_HUB_OFFLINE", None)       # the one time models may be downloaded
        _paddle_engine()
        print("PaddleOCR models are ready in ~/.paddlex")

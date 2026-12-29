"""Finds PDF text that cannot be repaired by rules, and reads it correctly with OCR.

Some decorative fonts store Hindi letter combinations as unrelated symbols
("Ìले·सी" for "फ्लेक्सी", "Ëलस" for "प्लस"). Unlike the doubled-sign damage handled by
devanagari_repair, that cannot be fixed with rules. Here each such line is read from the
rendered page by Azure AI Document Intelligence (OCR). The result is a list of (stored text, correct text)
pairs, swapped in for the broken lines before translation (pdf_inplace).

One OCR call per page that needs it. If OCR is not configured or fails, nothing
is replaced and the rest of the pipeline works as before.
"""
import io
import logging
import math
import re
from dataclasses import dataclass
from typing import List, Tuple

import pymupdf
from PIL import Image

from app.services.azure import ocr
from app.services.errors import ServiceError
from app.utils.locks import MUPDF_LOCK

logger = logging.getLogger("uvicorn.error")

DEV = "ऀ-ॿ"
# A Latin-1 letter / IPA / Latin Extended symbol glued to a Devanagari letter: a letter
# combination the font maps to the wrong character. Checked on the text as stored: the
# rules in devanagari_repair would delete these, losing the letters they stand for.
_UNREADABLE = re.compile(rf"(?<=[{DEV}])[·À-˿]|[·À-˿](?=[{DEV}])")

OCR_DPI = 300
MAX_SIDE = 4000            # pixels; Document Intelligence accepts up to 10,000
MAX_IMAGE_BYTES = 3_500_000  # under the 4 MB limit of the free tier
PAD = 3  # points around the area sent to OCR

Replacement = Tuple[str, str]  # (text as stored in the PDF, text as read by OCR)


@dataclass
class _Line:
    rect: pymupdf.Rect
    text: str


def find_unreadable_text(pdf_bytes: bytes) -> Tuple[List[Replacement], int]:
    """Return (replacements, number of OCR calls made)."""
    if not ocr.is_configured():
        return [], 0

    with MUPDF_LOCK:
        jobs = _find_lines(pdf_bytes)

    replacements: List[Replacement] = []
    calls = 0
    for page_number, clip, lines, all_lines, image in jobs:  # network calls: outside the lock
        calls += 1
        try:
            words = ocr.read_words(image)
        except ServiceError as exc:
            logger.warning("OCR of unreadable text failed on page %d: %s", page_number + 1, exc.message)
            continue
        scale = clip.width / _image_width(image)
        boxes = [(w.text, pymupdf.Rect(clip.x0 + w.box[0] * scale, clip.y0 + w.box[1] * scale,
                                       clip.x0 + w.box[2] * scale, clip.y0 + w.box[3] * scale)) for w in words]
        assigned = _assign(boxes, all_lines)
        for line in lines:
            read = " ".join(text for _, text in sorted(assigned.get(id(line), [])))
            if read and not _UNREADABLE.search(read):
                replacements.append((line.text, read))

    if replacements:
        logger.info("OCR read %d line(s) of unreadable PDF text", len(replacements))
    return replacements, calls


def _find_lines(pdf_bytes: bytes):
    """Per page with unreadable lines:
    (page number, clip, unreadable lines, all lines in the clip, rendered clip as PNG)."""
    jobs = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            lines, every = [], []
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    text = "".join(span["text"] for span in line["spans"]).strip()
                    if not text:
                        continue
                    item = _Line(pymupdf.Rect(line["bbox"]), text)
                    every.append(item)
                    if _UNREADABLE.search(text):
                        lines.append(item)
            if not lines:
                continue
            clip = pymupdf.Rect()
            for line in lines:
                clip |= line.rect
            clip = (clip + (-PAD, -PAD, PAD, PAD)) & page.rect
            dpi = min(OCR_DPI, int(MAX_SIDE * 72 / max(clip.width, clip.height)))
            pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
            image = pix.tobytes("png")
            if len(image) > MAX_IMAGE_BYTES:
                image = pix.tobytes("jpeg", jpg_quality=90)
            nearby = [line for line in every if line.rect.intersects(clip)]
            jobs.append((page.number, clip, lines, nearby, image))
    return jobs


def _image_width(image: bytes) -> int:
    with Image.open(io.BytesIO(image)) as picture:  # Pillow: this runs outside the PyMuPDF lock
        return picture.width


def _assign(boxes, lines):
    """Give each OCR word to the one line it belongs to: the word must lie mostly inside
    the line, and among those, the line with the most similar letter height wins (a big
    title line overlaps the small lines next to it).
    Returns {id(line): [(x, word), ...]}."""
    assigned = {}
    for text, box in boxes:
        area = box.width * box.height
        if area <= 0:
            continue
        best, best_score = None, None
        for line in lines:
            overlap = box & line.rect
            share = (overlap.width * overlap.height) / area if not overlap.is_empty else 0
            if share < 0.5:
                continue
            height_gap = abs(math.log(max(box.height, 0.1) / max(line.rect.height, 0.1)))
            score = height_gap - share
            if best_score is None or score < best_score:
                best, best_score = line, score
        if best is not None:
            assigned.setdefault(id(best), []).append((box.x0, text))
    return assigned

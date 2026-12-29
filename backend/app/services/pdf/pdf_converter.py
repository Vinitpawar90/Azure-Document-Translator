"""PDF helpers for translation: checks, removal of invisible text, finding scanned pages,
and splitting/joining runs of pages.

Text pages are translated in place (pdf_inplace); scanned pages (pictures with no text)
are found with scanned_pages() and handled by scanned_pdf.
"""
import logging
from typing import List, Sequence

import numpy as np
import pymupdf

from app.services.errors import ServiceError
from app.utils.locks import MUPDF_LOCK

logger = logging.getLogger("uvicorn.error")


def prepare_pdf(pdf_bytes: bytes) -> bytes:
    """Check the PDF can be opened, turn rotated pages upright and remove invisible text.
    Call before translating.

    Removing invisible text also strips the hidden OCR layer of "searchable" scans, so
    their pages then count as scanned (and are translated as pictures)."""
    with MUPDF_LOCK:
        _check_pdf(pdf_bytes)
        return _remove_hidden_text(_turn_upright(pdf_bytes))


def _turn_upright(pdf_bytes: bytes) -> bytes:
    """Pages stored turned (/Rotate, as landscape pages often are) rewritten without it, looking the same.

    PyMuPDF gives text positions on the page as stored, but pictures of the page as shown. The
    steps after this compare the two, which only works on pages that are not turned.
    """
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        turned = [page.number for page in doc if page.rotation]
        for number in turned:
            page = doc[number]
            crop, media = page.cropbox, page.mediabox
            if (crop.width, crop.height) != (media.width, media.height):
                # remove_rotation drops the crop: make the visible part the whole page first
                page.set_mediabox(pymupdf.Rect(crop.x0, media.y1 - crop.y1, crop.x1, media.y1 - crop.y0))
                page = doc.reload_page(page)
            page.remove_rotation()
        return doc.tobytes(garbage=3, deflate=True) if turned else pdf_bytes


def _check_pdf(pdf_bytes: bytes) -> None:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ServiceError("This file is not a valid PDF, or it is damaged.", status_code=400) from exc

    with doc:
        if doc.needs_pass:
            raise ServiceError("This PDF is password-protected. Remove the password and try again.", status_code=400)
        if doc.page_count == 0:
            raise ServiceError("This PDF has no pages.", status_code=400)


# ---------- scanned pages ----------

def scanned_pages(pdf_bytes: bytes) -> List[int]:
    """Numbers (0-based) of pages that are pictures with no text, i.e. scanned pages."""
    with MUPDF_LOCK, pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        return [page.number for page in doc
                if not page.get_text().strip() and page.get_images(full=False)]


def extract_pages(pdf_bytes: bytes, pages: Sequence[int]) -> bytes:
    """A new PDF made of the given consecutive pages (first..last)."""
    with MUPDF_LOCK, pymupdf.open(stream=pdf_bytes, filetype="pdf") as source, pymupdf.open() as part:
        part.insert_pdf(source, from_page=pages[0], to_page=pages[-1])
        return part.tobytes(garbage=3, deflate=True)


def join_pdfs(parts: Sequence[bytes]) -> bytes:
    with MUPDF_LOCK, pymupdf.open() as joined:
        for part in parts:
            with pymupdf.open(stream=part, filetype="pdf") as doc:
                joined.insert_pdf(doc)
        return joined.tobytes(garbage=4, deflate=True)  # 4: merge fonts the parts share


# ---------- invisible text ----------

# Resolution used to compare the page with and without its text
_CHECK_DPI = 96
# Largest pixel change (0-255) still counted as "looks the same": rounding noise from
# a nearly opaque picture over the text is 1-2, real visible text is 100+
_NOISE = 8


def _remove_hidden_text(pdf_bytes: bytes) -> bytes:
    """Remove text that readers cannot see (e.g. a copy of the text kept under a photo).

    Translated, such text would be written visibly on the page, often on top of a picture. A piece of text counts as invisible when the
    rendered page looks exactly the same without it.
    Returns the PDF unchanged when nothing is invisible (or anything goes wrong).
    """
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        bare = pymupdf.open(stream=pdf_bytes, filetype="pdf")  # same pages, text removed
    except Exception:
        return pdf_bytes
    removed = 0
    try:
        for page, bare_page in zip(doc, bare):
            rects = _invisible_text_rects(page, bare_page)
            for rect in rects:
                page.add_redact_annot(rect)
            if rects:
                page.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_NONE,
                    graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                    text=pymupdf.PDF_REDACT_TEXT_REMOVE,
                )
                removed += len(rects)
        if not removed:
            return pdf_bytes
        logger.info("Removed %d piece(s) of invisible text before conversion", removed)
        return doc.tobytes()
    except Exception:
        logger.exception("Could not check the PDF for invisible text; converting it as it is")
        return pdf_bytes
    finally:
        doc.close()
        bare.close()


def _invisible_text_rects(page, bare_page) -> list:
    spans = [pymupdf.Rect(span["bbox"])
             for block in page.get_text("dict")["blocks"]
             for line in block.get("lines", [])
             for span in line["spans"] if span["text"].strip()]
    spans = [rect for rect in spans if not rect.is_empty]
    if not spans:
        return []

    bare_page.add_redact_annot(bare_page.rect)
    bare_page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )
    with_text = _pixels(page)
    without_text = _pixels(bare_page)
    scale = _CHECK_DPI / 72

    invisible = []
    for rect in spans:
        if _looks_same(with_text, without_text, rect, scale) and not any(
            other is not rect and other.intersects(rect) and not _looks_same(with_text, without_text, other, scale)
            for other in spans
        ):
            invisible.append(rect)
    if len(invisible) == len(spans) and not page.get_images(full=False) and not page.get_drawings():
        # nothing on the page could be hiding the text: never empty a page on this check alone
        return []
    return invisible


def _pixels(page) -> np.ndarray:
    pix = page.get_pixmap(dpi=_CHECK_DPI, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n).astype(np.int16)


def _looks_same(a: np.ndarray, b: np.ndarray, rect, scale) -> bool:
    """True if the two renderings differ by no more than noise inside rect."""
    x0, y0 = max(0, int(rect.x0 * scale)), max(0, int(rect.y0 * scale))
    x1, y1 = min(a.shape[1], int(rect.x1 * scale) + 1), min(a.shape[0], int(rect.y1 * scale) + 1)
    if x1 <= x0 or y1 <= y0:
        return True
    return int(np.abs(a[y0:y1, x0:x1] - b[y0:y1, x0:x1]).max()) <= _NOISE

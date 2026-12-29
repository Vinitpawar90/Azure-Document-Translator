"""Translates scanned PDF pages (pages that are pictures with no text).

Each page is rendered as a picture, Azure AI Document Intelligence reads its lines,
Azure Translator translates them, and the translation is drawn over the original lines,
exactly like image translation. The pages are then put back into a PDF of the same page
sizes. Pages where no text is found, or that could not be read, are kept as they are.

Pages are processed a few at a time in parallel (the waiting is on Azure).
"""
import io
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import List, Optional, Tuple

import pymupdf
from PIL import Image

from app.services import job
from app.services.azure import ocr
from app.services.errors import ServiceError
from app.services.pictures.image_translator import translate_picture
from app.utils.locks import MUPDF_LOCK

logger = logging.getLogger("uvicorn.error")

RENDER_DPI = 200        # typical scan resolution: sharp enough for OCR, files stay small
MAX_SIDE = 4000         # pixels; very large pages are rendered at a lower resolution
MAX_PAGES = 50          # scanned pages per file (each takes a few seconds)
WORKERS = 4             # pages processed at the same time
JPEG_QUALITY = 85


@dataclass
class ScannedResult:
    content: bytes      # the translated PDF
    characters: int     # characters sent to Text Translation
    ocr_calls: int      # Document Intelligence calls (one per page)
    failed_pages: int = 0  # pages that could not be read or translated: the original is kept


def check_can_translate(page_count: int) -> None:
    if not ocr.is_configured():
        raise ServiceError(
            "This PDF is scanned (its pages are pictures). Translating scanned pages needs Azure AI "
            "Document Intelligence: fill in AZURE_DOCINTEL_KEY and AZURE_DOCINTEL_ENDPOINT in backend/.env "
            "and restart the backend.",
            status_code=422,
        )
    if page_count > MAX_PAGES:
        raise ServiceError(
            f"This PDF has {page_count} scanned pages. Scanned PDFs can have at most {MAX_PAGES} pages; "
            "split it into smaller files and try again.",
            status_code=413,
        )


def translate_scanned_pdf(pdf_bytes: bytes, target_language: str,
                          source_language: Optional[str] = None, part_of_file: bool = False) -> ScannedResult:
    """Translate every page of the PDF as a picture.

    part_of_file: the file has other pages too, so pages without text (a photo on the cover)
    are fine; on their own they mean there is nothing to translate, which is an error."""
    with MUPDF_LOCK, pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        page_count = doc.page_count
    check_can_translate(page_count)

    failures: List[ServiceError] = []

    def work(number: int) -> Tuple[Optional[bytes], int]:
        picture = _render(pdf_bytes, number)
        try:
            translated, characters = translate_picture(picture, target_language, source_language)
        except ServiceError as exc:  # one page must not lose the others, already paid for
            logger.warning("Scanned page %d could not be translated: %s", number + 1, exc.message)
            failures.append(exc)
            return None, 0
        if not characters:
            return None, 0  # no text on this page: keep the original page
        return _jpeg(translated), characters

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results: List[Tuple[Optional[bytes], int]] = list(pool.map(job.for_threads(work), range(page_count)))

    translated_any = any(characters for _, characters in results)
    if failures and not translated_any and not part_of_file:
        raise failures[0]
    if not translated_any and not part_of_file:
        raise ServiceError("No text was found on the scanned pages of this PDF.", status_code=422)

    with MUPDF_LOCK, pymupdf.open(stream=pdf_bytes, filetype="pdf") as source, pymupdf.open() as out:
        for number, (image, _) in enumerate(results):
            if image is None:
                out.insert_pdf(source, from_page=number, to_page=number)
            else:
                rect = source[number].rect  # page size as displayed (rotation applied)
                page = out.new_page(width=rect.width, height=rect.height)
                page.insert_image(page.rect, stream=image)
        content = out.tobytes(garbage=3, deflate=True)

    characters = sum(c for _, c in results)
    logger.info("Translated %d scanned page(s) with OCR", page_count)
    return ScannedResult(content, characters, ocr_calls=page_count, failed_pages=len(failures))


def _render(pdf_bytes: bytes, number: int) -> Image.Image:
    with MUPDF_LOCK, pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        page = doc[number]
        dpi = min(RENDER_DPI, int(MAX_SIDE * 72 / max(page.rect.width, page.rect.height)))
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=JPEG_QUALITY)
    return out.getvalue()

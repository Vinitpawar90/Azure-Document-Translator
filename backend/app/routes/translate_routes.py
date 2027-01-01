import asyncio
import contextlib
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app.config.settings import settings
from app.services import job as jobs, limits
from app.services.records import audit_service, history_service
from app.services.text import quality_check
from app.services.azure.azure_text_translator import finish_document
from app.services.azure.azure_translator import translate_document
from app.services.pictures.embedded_pictures import PictureResult, translate_office_pictures, translate_pdf_pictures
from app.services.errors import ServiceError
from app.services.records.history_service import TranslationRecord
from app.services.pictures.image_translator import translate_image
from app.services.pdf import scanned_pdf
from app.services.pdf.pdf_converter import extract_pages, join_pdfs, prepare_pdf, scanned_pages
from app.services.pdf.pdf_inplace import translate_pdf_in_place
from app.services.pdf.pdf_text_fix import find_unreadable_text
from app.services.text.text_repair import repair_office_file
from app.services.records.usage_service import estimate_cost
from app.utils.client import client_id_from
from app.utils.document_stats import count_characters, count_pages
from app.utils.file_validator import PDF_EXTENSION, check_unpacked_size, is_image, validate_file

router = APIRouter(tags=["translate"])
logger = logging.getLogger("uvicorn.error")

TRANSLATION_ID_HEADER = "X-Translation-Id"
NOTICE_HEADER = "X-Translation-Notice"

REPAIRED_NOTICE = (
    "The Hindi/Devanagari text stored in this file was damaged (a common font problem in "
    "PDFs made with design tools) and was repaired automatically before translation."
)
DAMAGED_NOTICE = (
    "The text stored in this file is damaged and could not be fully repaired, so parts of "
    "the translation may be wrong. A Word file or a properly exported PDF will give better results."
)
SCANNED_NOTICE = (
    "This PDF is scanned: its text was read from the page images (OCR) and the translation was "
    "drawn onto them, so please check it, especially names and numbers."
)
CRAMPED_NOTICE = (
    "Some translated passages were much longer than the original and were set in a smaller "
    "font to fit their space, so please check the layout."
)
PICTURES_NOTICE = (
    "The text inside {count} picture(s) in this file was translated too: it was read from the "
    "picture (OCR), so please check it, especially names and numbers."
)
PICTURES_SKIPPED_NOTICE = (
    "{count} picture(s) in this file may contain text that was not translated{reason}."
)
PICTURES_FAILED_NOTICE = (
    "{count} picture(s) in this file could not be read, so any text in them was not translated. "
    "Please translate the file again if they matter."
)
PAGES_FAILED_NOTICE = (
    "{count} scanned page(s) could not be read and were left untranslated. "
    "Please translate the file again to try them once more."
)
NOTHING_NOTICE = (
    "No readable text was found in this file, so it was returned unchanged. If you can see text in it, "
    "it is stored as drawings: a scan or picture of the pages (JPG, PNG) can be translated instead."
)
CANCELLED = "Cancelled by the user."
CLIENT_GONE = 499  # nobody is there to read the answer
UNEXPECTED = "Something went wrong while translating this file. Please try again, or tell us with Send feedback."

MIXED_NOTICE = (
    "Some pages of this PDF are scanned: their text was read from the page images (OCR) and the "
    "translation was drawn onto them, so please check those pages."
)


@dataclass
class Outcome:
    content: bytes
    extension: str
    mime_type: str
    characters: int
    pages: int
    images: int = 0
    repaired: bool = False      # damaged Devanagari text was repaired
    still_damaged: bool = False
    ocr_calls: int = 0          # Document Intelligence calls (images, scanned or unreadable PDF pages)
    text_characters: int = 0    # part of `characters` sent to Text Translation (images, scanned pages)
    scanned_pages: int = 0      # PDF pages translated as pictures
    cramped: int = 0            # PDF passages set much smaller than the original to fit
    pictures_translated: int = 0  # pictures inside the file whose text was translated
    pictures_skipped: int = 0     # pictures that may hold text but were not read
    pictures_failed: int = 0      # pictures that could not be read, kept as they were
    failed_pages: int = 0         # scanned pages that could not be read, kept as they were
    pictures_unread_reason: str = ""
    quality: Optional[quality_check.QualityResult] = None

    def add_pictures(self, result: PictureResult, reason: str = "") -> None:
        """Count the pictures translated inside the file (and their OCR and characters)."""
        self.content = result.content
        self.pictures_translated += result.translated
        self.pictures_skipped += result.skipped
        self.pictures_failed += result.failed
        self.ocr_calls += result.ocr_calls
        self.characters += result.characters
        self.text_characters += result.characters
        self.images += result.translated
        if result.skipped and reason:
            self.pictures_unread_reason = reason

    def notices(self) -> str:
        found = []
        if self.scanned_pages:
            found.append(SCANNED_NOTICE if self.scanned_pages >= self.pages else MIXED_NOTICE)
        if self.failed_pages:
            found.append(PAGES_FAILED_NOTICE.format(count=self.failed_pages))
        if self.still_damaged:
            found.append(DAMAGED_NOTICE)
        elif self.repaired:
            found.append(REPAIRED_NOTICE)
        if self.cramped:
            found.append(CRAMPED_NOTICE)
        if self.pictures_translated:
            found.append(PICTURES_NOTICE.format(count=self.pictures_translated))
        if self.pictures_skipped:
            found.append(PICTURES_SKIPPED_NOTICE.format(count=self.pictures_skipped,
                                                        reason=self.pictures_unread_reason))
        if self.pictures_failed:
            found.append(PICTURES_FAILED_NOTICE.format(count=self.pictures_failed))
        if not self.characters and not found:
            found.append(NOTHING_NOTICE)
        if self.quality is not None and self.quality.notice():
            found.append(self.quality.notice())
        return " ".join(found)


@router.post("/translate")
async def translate(
    request: Request,
    file: UploadFile = File(...),
    target_language: str = Form(...),
    source_language: Optional[str] = Form(None),
):
    started = time.perf_counter()
    original_name = file.filename or "unnamed"
    # "auto" or empty means let Azure detect the source language
    source = source_language if source_language and source_language != "auto" else None

    translation_id = history_service.new_id()
    record = TranslationRecord(
        client_id=client_id_from(request),
        original_name=original_name,
        original_type=Path(original_name).suffix.lower() or None,
        original_size=file.size or 0,
        source_language=source,
        target_language=target_language,
    )

    try:
        await run_in_threadpool(limits.check, record.client_id, request.client.host if request.client else None)
    except ServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    job = jobs.start()
    watcher = asyncio.create_task(_cancel_when_gone(request, job))
    try:
        ext, mime_type = validate_file(file.filename, file.size or 0)
        content = await file.read(settings.MAX_FILE_SIZE_MB * 1024 * 1024)
        check_unpacked_size(content, ext)
        await run_in_threadpool(limits.check_file, record.client_id, content, ext)
        outcome = await _run(content, Path(original_name).stem, ext, mime_type, target_language, source)
        # what the user gets is checked for text left in the original language
        outcome.quality = await run_in_threadpool(quality_check.check, outcome.content, outcome.extension,
                                                  target_language)
    except (Exception, jobs.Cancelled) as exc:
        if isinstance(exc, HTTPException):
            status, message = exc.status_code, exc.detail
        elif isinstance(exc, ServiceError):
            status, message = exc.status_code, exc.message
        elif isinstance(exc, jobs.Cancelled):
            status, message = CLIENT_GONE, CANCELLED
        else:
            logger.exception("Translation %s failed unexpectedly", translation_id)
            status, message = 500, UNEXPECTED
        record.status, record.error_message = "failed", str(message)
        record.duration_ms = _elapsed_ms(started)
        await run_in_threadpool(_record_failure, request, translation_id, record, status, job)
        raise HTTPException(status_code=status, detail=message) from exc
    finally:
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher

    output_name = f"{Path(original_name).stem}_{target_language}{outcome.extension}"
    record.output_name, record.output_type, record.output_mime = output_name, outcome.extension, outcome.mime_type
    record.characters, record.pages, record.images = outcome.characters, outcome.pages, outcome.images
    record.scanned_pages = outcome.scanned_pages
    record.pictures_translated, record.pictures_skipped = outcome.pictures_translated, outcome.pictures_skipped
    if outcome.quality is not None and outcome.quality.checked:
        record.words, record.untranslated_words = outcome.quality.words, outcome.quality.leftover_words
        record.untranslated_phrases = outcome.quality.phrases
    record.duration_ms = _elapsed_ms(started)
    await run_in_threadpool(_record_success, request, translation_id, record, content, outcome, job)

    headers = {"Content-Disposition": content_disposition(output_name), TRANSLATION_ID_HEADER: translation_id}
    notice = outcome.notices()
    if notice:
        headers[NOTICE_HEADER] = quote(notice)  # headers must be ASCII
    return Response(content=outcome.content, media_type=outcome.mime_type, headers=headers)


async def _cancel_when_gone(request: Request, job: jobs.Job) -> None:
    """Stop paying for a translation nobody is waiting for: the user cancelled or closed the page."""
    while not await request.is_disconnected():
        await asyncio.sleep(1)
    job.cancel()


def content_disposition(filename: str) -> str:
    ext = Path(filename).suffix
    # quotes, backslashes and control characters would break the header
    ascii_name = re.sub(r'[\x00-\x1f\x7f"\\]', "", filename.encode("ascii", "ignore").decode()) or f"translated{ext}"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


async def _run(content: bytes, stem: str, ext: str, mime_type: str,
               target_language: str, source: Optional[str]) -> Outcome:
    if ext == PDF_EXTENSION:
        return await _translate_pdf(content, target_language, source)

    if is_image(ext):
        translated, characters, pages = await run_in_threadpool(translate_image, content, ext, target_language, source)
        return Outcome(translated, ext, mime_type, characters, pages=pages, images=pages,
                       text_characters=characters, ocr_calls=pages)

    pages_source = content
    repair = await run_in_threadpool(repair_office_file, content, ext)  # only DOCX/PPTX; else unchanged
    content = repair.content
    characters = count_characters(content, ext)
    translated = await run_in_threadpool(
        translate_document, content, f"{stem}{ext}", mime_type, target_language, source
    )
    jobs.billed(document_characters=characters)
    # English Azure left untranslated (quoted titles, names of events): translated on its own
    translated = await run_in_threadpool(finish_document, translated, ext, target_language, source)
    outcome = Outcome(translated, ext, mime_type, characters, count_pages(pages_source, ext, characters),
                      repaired=repair.repaired, still_damaged=repair.still_damaged)
    # text inside the file's pictures (Azure translates only the document's own text)
    pictures = await run_in_threadpool(translate_office_pictures, translated, ext, target_language, source)
    outcome.add_pictures(pictures, _unread_reason())
    return outcome


async def _translate_pdf(content: bytes, target_language: str, source: Optional[str]) -> Outcome:
    """Normal PDFs have their text translated in place. Scanned pages (pictures with no text)
    are translated like images. A PDF with both is split into runs of each kind, each run
    translated its own way, and the results joined back in order."""
    prepared = await run_in_threadpool(prepare_pdf, content)
    scanned = set(await run_in_threadpool(scanned_pages, prepared))
    total = await run_in_threadpool(count_pages, content, PDF_EXTENSION, 0)

    if not scanned:
        return await _translate_text_pdf(prepared, target_language, source, total)

    scanned_pdf.check_can_translate(len(scanned))
    if len(scanned) == total:
        return await _translate_scanned(prepared, target_language, source, total)

    parts = []
    totals = Outcome(b"", PDF_EXTENSION, "application/pdf", 0, total)
    for is_scanned, pages in _runs(total, scanned):
        part = await run_in_threadpool(extract_pages, prepared, pages)
        if is_scanned:
            result = await _translate_scanned(part, target_language, source, len(pages), part_of_file=True)
        else:
            result = await _translate_text_pdf(part, target_language, source, len(pages))
        parts.append(result.content)
        totals.characters += result.characters
        totals.text_characters += result.text_characters
        totals.ocr_calls += result.ocr_calls
        if result.characters:  # a photo page without text was not translated as a scan
            totals.scanned_pages += result.scanned_pages
        totals.repaired = totals.repaired or result.repaired
        totals.still_damaged = totals.still_damaged or result.still_damaged
        totals.cramped += result.cramped
        totals.images += result.images
        totals.pictures_translated += result.pictures_translated
        totals.pictures_skipped += result.pictures_skipped
        totals.pictures_failed += result.pictures_failed
        totals.failed_pages += result.failed_pages
        totals.pictures_unread_reason = totals.pictures_unread_reason or result.pictures_unread_reason

    totals.content = await run_in_threadpool(join_pdfs, parts)
    return totals


async def _translate_scanned(pdf: bytes, target_language: str, source: Optional[str], pages: int,
                             part_of_file: bool = False) -> Outcome:
    result = await run_in_threadpool(scanned_pdf.translate_scanned_pdf, pdf, target_language, source, part_of_file)
    return Outcome(result.content, PDF_EXTENSION, "application/pdf", result.characters, pages,
                   text_characters=result.characters, ocr_calls=result.ocr_calls, scanned_pages=pages,
                   failed_pages=result.failed_pages)


async def _translate_text_pdf(prepared: bytes, target_language: str, source: Optional[str],
                              pages: int) -> Outcome:
    """Translate the text where it stands on each page, so pictures, shapes and lines stay put."""
    replacements, ocr_calls = await run_in_threadpool(find_unreadable_text, prepared)
    result = await run_in_threadpool(translate_pdf_in_place, prepared, target_language, source, replacements)
    outcome = Outcome(result.content, PDF_EXTENSION, "application/pdf", result.characters, pages,
                      text_characters=result.characters, ocr_calls=ocr_calls,
                      repaired=result.repaired, still_damaged=result.still_damaged, cramped=result.cramped)
    # text inside the PDF's pictures (diagrams, screenshots, charts saved as images)
    pictures = await run_in_threadpool(translate_pdf_pictures, result.content, target_language, source)
    outcome.add_pictures(pictures, _unread_reason())
    return outcome


def _unread_reason() -> str:
    """Why pictures were left unread, for the user's notice."""
    from app.services.azure import ocr

    if not ocr.is_configured():
        return " (reading text in pictures is not set up on this server)"
    return " (the file has more pictures than are read in one translation)"


def _runs(total: int, scanned: set):
    """Consecutive pages of the same kind: [(is_scanned, [page numbers]), ...]."""
    runs = []
    for number in range(total):
        kind = number in scanned
        if runs and runs[-1][0] == kind:
            runs[-1][1].append(number)
        else:
            runs.append((kind, [number]))
    return runs


# ---------- recording (never makes a translation fail) ----------

def _record_success(request: Request, translation_id: str, record: TranslationRecord,
                    original: bytes, outcome: Outcome, job: jobs.Job) -> None:
    try:
        record.cost_inr = _cost(job)
        history_service.save(translation_id, record, original, outcome.content)
    except Exception:
        logger.exception("Could not save translation %s to the database", translation_id)
        return
    audit_service.log(
        "translate", request, translation_id,
        file_type=record.original_type, output_type=record.output_type, size=record.original_size,
        source=record.source_language or "auto", target=record.target_language,
        pages=record.pages, characters=record.characters, cost_inr=record.cost_inr,
        duration_ms=record.duration_ms,
        text_repaired=outcome.repaired, text_still_damaged=outcome.still_damaged, ocr_calls=job.ocr_calls,
        scanned_pages=outcome.scanned_pages,
        pictures_translated=outcome.pictures_translated, pictures_skipped=outcome.pictures_skipped,
        pictures_failed=outcome.pictures_failed, failed_pages=outcome.failed_pages,
        untranslated_words=record.untranslated_words,
    )


def _record_failure(request: Request, translation_id: str, record: TranslationRecord, status: int,
                    job: jobs.Job) -> None:
    try:
        record.cost_inr = _cost(job)  # a translation that failed half way was still billed
        history_service.save(translation_id, record)
    except Exception:
        logger.exception("Could not save failed translation %s to the database", translation_id)
        return
    audit_service.log(
        "translate_failed", request, translation_id,
        file_type=record.original_type, size=record.original_size,
        target=record.target_language, status=status, error=record.error_message, cost_inr=record.cost_inr,
    )


def _cost(job: jobs.Job) -> float:
    return estimate_cost(job.document_characters, job.text_characters, job.ocr_calls)


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)

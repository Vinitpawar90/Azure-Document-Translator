"""Translates the text inside pictures placed in documents: Word, PowerPoint, Excel and PDF.

Azure Document Translation translates a document's text but not text drawn inside its
pictures (a screenshot, a diagram, a chart saved as an image, a scanned form pasted in),
and the PDF translator only rewrites the PDF's own text. Here each picture is read with
OCR, its lines are translated and drawn back in place (image_translator), and the picture
is put back in the file in its own format, at its own size. A picture keeps its
transparency, and one shown many times is translated once.

Pictures with no text are left exactly as they are. Pictures too small to hold readable
text (icons, bullets, lines) are not sent to OCR at all. Without Document Intelligence in
backend/.env, pictures are left untranslated and the user is told. A picture that fails is
kept as it was and the user is told: this never makes a translation fail.
"""
import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pymupdf
from PIL import Image

from app.services import job
from app.services.azure import ocr
from app.services.pictures.image_translator import translate_picture
from app.utils.locks import MUPDF_LOCK

logger = logging.getLogger("uvicorn.error")

# a picture needs this many pixels on its shorter side to hold readable text (icons, bullets have fewer)
MIN_PIXELS = 60
MAX_PIXELS = 10000           # Document Intelligence's limit
MIN_SHOWN_POINTS = 36        # a PDF picture shown smaller than half an inch holds no readable text
MAX_PICTURES = 60            # per file: OCR is paid per picture, and each takes a second or two
WORKERS = 4                  # pictures read at the same time (the waiting is on Azure)

# pictures Office stores as files of their own (vector pictures, EMF/WMF/SVG, hold real text
# Azure may not reach, but cannot be redrawn here; GIFs are rare and could not be saved back as GIF)
_OFFICE_MEDIA = re.compile(r"^(?:word|ppt|xl)/media/[^/]+\.(png|jpe?g|bmp|tiff?)$", re.I)
_SAVE_FORMAT = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "bmp": "BMP", "tif": "TIFF", "tiff": "TIFF"}


@dataclass
class PictureResult:
    content: bytes
    translated: int = 0      # pictures with text, translated
    characters: int = 0      # characters sent to Text Translation
    ocr_calls: int = 0       # pictures read with OCR (each one is paid)
    failed: int = 0          # pictures that could not be read or translated, kept as they were
    skipped: int = 0         # pictures that may hold text but were not read (no OCR set up, or over the limit)


# ---------- the picture itself ----------

def _flatten(image: Image.Image) -> Tuple[Image.Image, Optional[np.ndarray]]:
    """(RGB picture on white, its alpha channel or None)."""
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat, np.asarray(rgba.getchannel("A")).copy()
    return image.convert("RGB"), None


def _with_alpha(original: Image.Image, translated: Image.Image, alpha: Optional[np.ndarray]) -> Image.Image:
    """The translated picture with the original's transparency, made opaque where it was drawn on."""
    if alpha is None:
        return translated
    drawn = np.any(np.asarray(original, dtype=np.int16) != np.asarray(translated, dtype=np.int16), axis=2)
    result = translated.convert("RGBA")
    result.putalpha(Image.fromarray(np.where(drawn, 255, alpha).astype(np.uint8)))
    return result


def _readable(width: int, height: int) -> bool:
    return min(width, height) >= MIN_PIXELS and max(width, height) <= MAX_PIXELS


def _translate_one(image: Image.Image, target_language: str, source_language: Optional[str]
                   ) -> Tuple[Optional[Image.Image], int]:
    """(translated picture or None when it holds no text, characters translated)."""
    flat, alpha = _flatten(image)
    translated, characters = translate_picture(flat, target_language, source_language)
    if not characters:
        return None, 0
    return _with_alpha(flat, translated, alpha), characters


@dataclass
class _Done:
    """What became of one picture."""
    data: Optional[bytes] = None  # the translated picture; None: keep the original
    characters: int = 0
    read: bool = False
    failed: bool = False


def _run_all(jobs: Dict[str, Callable[[], Optional[Image.Image]]], fmt: Callable[[str, Image.Image], str],
             target_language: str, source_language: Optional[str]) -> Dict[str, _Done]:
    """Translate each picture, several at a time. jobs open their picture only when it is its
    turn, and fmt names the format to save it in, so few pictures are in memory at once."""
    def work(key: str, load) -> _Done:
        done = _Done()
        try:
            image = load()
            if image is None:
                return done
            done.read = True
            translated, done.characters = _translate_one(image, target_language, source_language)
            if translated is not None:
                done.data = _encode(translated, fmt(key, translated))
        except Exception:
            logger.warning("Could not translate the text in picture %s; keeping it as it was", key, exc_info=True)
            return _Done(read=done.read, failed=True)
        return done

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return dict(zip(jobs, pool.map(job.for_threads(work), jobs.keys(), jobs.values())))


def _largest(sizes: Dict[str, Tuple[int, int]], result: PictureResult) -> List[str]:
    """The pictures to read: the largest are the likeliest to hold text. The rest count as skipped."""
    result.skipped = max(0, len(sizes) - MAX_PICTURES)
    return sorted(sizes, key=lambda key: -(sizes[key][0] * sizes[key][1]))[:MAX_PICTURES]


def _encode(image: Image.Image, fmt: str) -> bytes:
    out = io.BytesIO()
    if fmt == "JPEG":
        image.convert("RGB").save(out, "JPEG", quality=92)
    elif fmt == "BMP":
        image.convert("RGB").save(out, "BMP")
    else:
        image.save(out, fmt)
    return out.getvalue()


# ---------- Word, PowerPoint, Excel ----------

def translate_office_pictures(content: bytes, extension: str, target_language: str,
                              source_language: Optional[str] = None) -> PictureResult:
    """The DOCX/PPTX/XLSX with the text inside its pictures translated."""
    import zipfile

    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        return PictureResult(content)
    sizes: Dict[str, Tuple[int, int]] = {}
    for name in archive.namelist():
        if not _OFFICE_MEDIA.match(name):
            continue
        try:
            with Image.open(io.BytesIO(archive.read(name))) as picture:  # reads the size only
                if _readable(*picture.size):
                    sizes[name] = picture.size
        except Exception:
            continue  # not a picture Pillow can open (a broken or unusual file): left as it is
    result = PictureResult(content)
    if not sizes:
        return result
    if not ocr.is_configured():
        result.skipped = len(sizes)
        return result

    def load(name: str) -> Image.Image:
        picture = Image.open(io.BytesIO(archive.read(name)))
        picture.load()
        return picture

    jobs = {name: partial(load, name) for name in _largest(sizes, result)}
    done = _run_all(jobs, lambda name, _: _SAVE_FORMAT[name.rsplit(".", 1)[1].lower()],
                    target_language, source_language)
    replaced = {}
    for name, picture in done.items():
        result.ocr_calls += picture.read
        result.failed += picture.failed
        if picture.data is not None:
            replaced[name] = picture.data
            result.translated += 1
            result.characters += picture.characters
    if not replaced:
        return result

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for item in archive.infolist():
            target.writestr(item, replaced.get(item.filename) or archive.read(item.filename))
    result.content = output.getvalue()
    return result


# ---------- PDF ----------

def _pdf_picture(doc, xref: int) -> Optional[Image.Image]:
    """The picture as stored in the PDF (with its transparency), or None if it cannot be read."""
    try:
        pixmap = pymupdf.Pixmap(doc, xref)
        mask_xref = doc.extract_image(xref).get("smask") or 0
        if pixmap.colorspace and pixmap.colorspace.n not in (1, 3):  # CMYK and the like
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
        if mask_xref:
            pixmap = pymupdf.Pixmap(pixmap, pymupdf.Pixmap(doc, mask_xref))
        mode = {1: "L", 2: "LA", 3: "RGB", 4: "RGBA"}.get(pixmap.n)
        if mode is None:
            return None
        return Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)
    except Exception:
        return None


def translate_pdf_pictures(pdf_bytes: bytes, target_language: str,
                           source_language: Optional[str] = None,
                           keep_pages: Callable[[int], bool] = lambda number: False) -> PictureResult:
    """The PDF with the text inside its pictures translated (pages for which keep_pages is
    true, such as scanned pages translated as a whole, are not looked at)."""
    result = PictureResult(pdf_bytes)
    with MUPDF_LOCK:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            sizes: Dict[str, Tuple[int, int]] = {}
            for page in doc:
                if keep_pages(page.number):
                    continue
                for info in page.get_image_info(xrefs=True):
                    xref, box = info.get("xref") or 0, pymupdf.Rect(info["bbox"])
                    key = str(xref)
                    if not xref or key in sizes or min(box.width, box.height) < MIN_SHOWN_POINTS:
                        continue
                    if _readable(info["width"], info["height"]):
                        sizes[key] = (info["width"], info["height"])
        finally:
            doc.close()
    if not sizes:
        return result
    if not ocr.is_configured():
        result.skipped = len(sizes)
        return result

    def load(key: str) -> Optional[Image.Image]:
        with MUPDF_LOCK, pymupdf.open(stream=pdf_bytes, filetype="pdf") as source:
            return _pdf_picture(source, int(key))

    jobs = {key: partial(load, key) for key in _largest(sizes, result)}
    done = _run_all(jobs, lambda _, image: "JPEG" if image.mode == "RGB" else "PNG", target_language, source_language)
    result.ocr_calls = sum(picture.read for picture in done.values())
    result.failed = sum(picture.failed for picture in done.values())
    changed = {key: picture for key, picture in done.items() if picture.data is not None}
    if not changed:
        return result

    with MUPDF_LOCK:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            for key, picture in changed.items():
                xref = int(key)
                page = next((p for p in doc if any(i.get("xref") == xref for i in p.get_image_info(xrefs=True))),
                            None)
                if page is None:
                    continue
                try:
                    page.replace_image(xref, stream=picture.data)  # every page showing it changes
                except Exception:
                    logger.warning("Could not put translated picture %s back into the PDF", key, exc_info=True)
                    result.failed += 1
                    continue
                result.translated += 1
                result.characters += picture.characters
            if result.translated:
                result.content = doc.tobytes(garbage=3, deflate=True)
        finally:
            doc.close()
    return result

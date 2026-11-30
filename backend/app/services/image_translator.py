"""Translates the text inside an image and returns an image in the same format.

1. Azure AI Document Intelligence (OCR) finds each line of text and its position.
2. Azure Translator translates the lines.
3. Each original line is covered with its own background colour and the translation is
   written in the same place, in a matching text colour, sized to fit.

Drawing uses PyMuPDF, which shapes complex scripts (Hindi, Marathi, Tamil, Arabic,
Chinese, ...) correctly; Pillow alone cannot.
"""
import html
import io
import math
from typing import List, Optional, Tuple

import numpy as np
import pymupdf
from PIL import Image, ImageOps

from app.services.azure_text_translator import translate_texts
from app.services.ocr import TextLine, read_text_lines
from app.services.errors import ServiceError
from app.utils.locks import MUPDF_LOCK

# Pillow format name for each extension (the output keeps the input's format)
SAVE_FORMATS = {
    ".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".bmp": "BMP",
    ".tif": "TIFF", ".tiff": "TIFF", ".webp": "WEBP",
}
SAVE_OPTIONS = {"JPEG": {"quality": 95}, "WEBP": {"quality": 92}}

# Formats the OCR services accept as they are; others (WEBP) are sent as PNG
OCR_FORMATS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

# Document Intelligence limits for image dimensions
MIN_SIDE, MAX_SIDE = 50, 10000


def translate_image(
    image_bytes: bytes,
    extension: str,
    target_language: str,
    source_language: Optional[str] = None,
) -> Tuple[bytes, int]:
    """Return (translated image in the upload's format, characters sent for translation)."""
    image, was_rotated = _open_image(image_bytes)
    width, height = image.size
    if min(width, height) < MIN_SIDE or max(width, height) > MAX_SIDE:
        raise ServiceError(
            f"Image must be between {MIN_SIDE} and {MAX_SIDE} pixels on each side "
            f"(this one is {width} × {height}).",
            status_code=400,
        )

    # Send OCR the bytes in the same orientation we draw on
    if extension in OCR_FORMATS and not was_rotated:
        ocr_bytes = image_bytes
    else:
        ocr_bytes = _encode(image, "JPEG" if extension in (".jpg", ".jpeg") else "PNG")

    result, characters = translate_picture(image, target_language, source_language, ocr_bytes)
    if not characters:
        raise ServiceError("No text was found in this image.", status_code=422)
    return _encode(result, SAVE_FORMATS[extension]), characters


def translate_picture(
    image: Image.Image,
    target_language: str,
    source_language: Optional[str] = None,
    ocr_bytes: Optional[bytes] = None,
) -> Tuple[Image.Image, int]:
    """Translate the text drawn in an RGB picture (an image, or a scanned PDF page).

    Returns (picture with the translation drawn in, characters translated). When no text
    is found, the picture is returned unchanged with 0 characters. Safe to call from
    several threads: only the drawing step holds the PyMuPDF lock.
    """
    if ocr_bytes is None:
        ocr_bytes = _encode(image, "JPEG")
    lines = [line for line in read_text_lines(ocr_bytes) if line.text.strip()]
    if not lines:
        return image, 0

    translations = translate_texts([line.text for line in lines], target_language, source_language)

    with MUPDF_LOCK:
        result = _draw_translations(image, lines, translations)
    return result, sum(len(line.text) for line in lines)


# ---------- image helpers ----------

def _open_image(image_bytes: bytes) -> Tuple[Image.Image, bool]:
    """Open the upload as RGB, applying the camera's EXIF rotation. Returns (image, rotated)."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as original:
            original.load()
            rotated = _has_rotation(original)
            upright = ImageOps.exif_transpose(original)
            if upright.mode in ("RGBA", "LA") or "transparency" in upright.info:
                rgba = upright.convert("RGBA")
                image = Image.new("RGB", rgba.size, (255, 255, 255))
                image.paste(rgba, mask=rgba.getchannel("A"))
            else:
                image = upright.convert("RGB")
            return image, rotated
    except Exception as exc:  # Pillow raises several error types for bad images
        raise ServiceError("This image could not be opened. It may be damaged.", status_code=400) from exc


def _has_rotation(image: Image.Image) -> bool:
    return image.getexif().get(0x0112, 1) not in (1, None)  # 0x0112 = EXIF Orientation


def _encode(image: Image.Image, fmt: str) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **SAVE_OPTIONS.get(fmt, {}))
    return out.getvalue()


# ---------- drawing ----------

def _draw_translations(image: Image.Image, lines: List[TextLine], translations: List[str]) -> Image.Image:
    width, height = image.size
    pixels = np.asarray(image)

    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)  # 1 point = 1 pixel
    page.insert_image(page.rect, stream=_encode(image, "PNG"))

    for line, text in zip(lines, translations):
        x0, y0, x1, y1 = line.box
        pad = max(1.0, (y1 - y0) * 0.08)
        box = pymupdf.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad) & page.rect
        if box.is_empty or box.width < 2 or box.height < 2:
            continue

        background, text_color = _pick_colors(pixels, box)
        page.draw_rect(box, color=None, fill=background, overlay=True)
        _write_fitted(page, box, text, text_color)

    pix = page.get_pixmap(dpi=72, alpha=False)
    doc.close()
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _write_fitted(page, box, text: str, color: Tuple[int, int, int]) -> None:
    """Write text inside the box, shrinking it to fit and centring it vertically."""
    # Start large; scale_low=0 lets PyMuPDF shrink it only as much as needed to fit
    css = (
        "* { margin: 0; padding: 0; font-family: sans-serif; line-height: 1; white-space: nowrap; "
        f"font-size: {box.height * 0.9:.1f}px; color: rgb{color}; }}"
    )
    content = html.escape(text)

    # Measure on a scratch page first, so the text can be centred vertically
    scratch = pymupdf.open()
    spare, _scale = scratch.new_page(width=page.rect.width, height=page.rect.height).insert_htmlbox(
        box, content, css=css, scale_low=0
    )
    scratch.close()

    offset = max(0.0, spare / 2) if spare > 0 else 0.0
    page.insert_htmlbox(box + (0, offset, 0, offset), content, css=css, scale_low=0)


def _pick_colors(pixels: np.ndarray, box) -> Tuple[Tuple[float, float, float], Tuple[int, int, int]]:
    """Background = typical colour around the box edge; text = the colour most unlike it."""
    h, w, _ = pixels.shape
    x0, y0 = max(int(box.x0), 0), max(int(box.y0), 0)
    x1, y1 = min(math.ceil(box.x1), w), min(math.ceil(box.y1), h)
    region = pixels[y0:y1, x0:x1].reshape(-1, 3).astype(float)

    edge = np.concatenate([
        pixels[y0, x0:x1], pixels[y1 - 1, x0:x1], pixels[y0:y1, x0], pixels[y0:y1, x1 - 1],
    ]).astype(float)
    background = np.median(edge, axis=0)

    distance = np.linalg.norm(region - background, axis=1)
    ink = region[distance >= np.percentile(distance, 92)]
    text = np.median(ink, axis=0) if len(ink) else np.zeros(3)

    # Too little contrast: use black or white, whichever stands out from the background
    if np.linalg.norm(text - background) < 80:
        luminance = 0.299 * background[0] + 0.587 * background[1] + 0.114 * background[2]
        text = np.zeros(3) if luminance > 128 else np.full(3, 255.0)

    return tuple(background / 255.0), tuple(int(c) for c in text)

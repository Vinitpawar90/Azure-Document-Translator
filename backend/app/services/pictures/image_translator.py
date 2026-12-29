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
from PIL.TiffImagePlugin import AppendingTiffWriter

from app.services.text import keep_as_is
from app.services.azure.azure_text_translator import translate_texts
from app.services.azure.ocr import TextLine, read_text_lines
from app.services.errors import ServiceError
from app.utils.locks import MUPDF_LOCK

# Pillow format name for each extension (the output keeps the input's format)
SAVE_FORMATS = {
    ".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".bmp": "BMP",
    ".tif": "TIFF", ".tiff": "TIFF", ".webp": "WEBP",
}
SAVE_OPTIONS = {"JPEG": {"quality": 95}, "WEBP": {"quality": 92}, "TIFF": {"compression": "tiff_deflate"}}

# Formats the OCR services accept as they are; others (WEBP) are sent as PNG
OCR_FORMATS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

# Document Intelligence limits for image dimensions
MIN_SIDE, MAX_SIDE = 50, 10000
MAX_TIFF_PAGES = 50  # each page is read with OCR and takes a few seconds


def translate_image(
    image_bytes: bytes,
    extension: str,
    target_language: str,
    source_language: Optional[str] = None,
) -> Tuple[bytes, int, int]:
    """Return (translated image in the upload's format, characters sent for translation, pages).

    A TIFF may hold several pages (a scanned or faxed document): each is translated."""
    if extension in (".tif", ".tiff") and _page_count(image_bytes) > 1:
        return _translate_tiff_pages(image_bytes, target_language, source_language)

    image, was_rotated = _open_image(image_bytes)
    width, height = image.size
    if not _size_allowed(image):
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
        raise ServiceError("No text to translate was found in this image.", status_code=422)
    return _encode(result, SAVE_FORMATS[extension]), characters, 1


def _translate_tiff_pages(image_bytes: bytes, target_language: str,
                          source_language: Optional[str]) -> Tuple[bytes, int, int]:
    """Every page of the TIFF translated, one at a time (whole scans held in memory add up)."""
    out, characters = io.BytesIO(), 0
    with Image.open(io.BytesIO(image_bytes)) as original, AppendingTiffWriter(out, True) as pages:
        count = original.n_frames
        if count > MAX_TIFF_PAGES:
            raise ServiceError(f"This TIFF has {count} pages. It can have at most {MAX_TIFF_PAGES}; "
                               "split it into smaller files and try again.", status_code=413)
        for number in range(count):
            try:
                original.seek(number)
                page = _upright(original)
            except Exception as exc:  # Pillow raises several error types for bad images
                raise ServiceError(f"Page {number + 1} of this image could not be opened. It may be damaged.",
                                   status_code=400) from exc
            resolution = original.info.get("dpi")
            if _size_allowed(page):  # else too small to hold text (a thumbnail) or to be read: kept
                page, found = translate_picture(page, target_language, source_language)
                characters += found
            page.save(pages, "TIFF", **SAVE_OPTIONS["TIFF"], **({"dpi": resolution} if resolution else {}))
            pages.newFrame()
    if not characters:
        raise ServiceError("No text to translate was found in this image.", status_code=422)
    return out.getvalue(), characters, count


def _size_allowed(image: Image.Image) -> bool:
    return min(image.size) >= MIN_SIDE and max(image.size) <= MAX_SIDE


def _page_count(image_bytes: bytes) -> int:
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            return getattr(image, "n_frames", 1)
    except Exception:
        return 1  # damaged: _open_image tells the user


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
    # lines listed in keep_as_is.txt (logos, taglines) are left as they are: not covered, not redrawn
    lines = [line for line in lines if not keep_as_is.keep(line.text)]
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
            return _upright(original), _has_rotation(original)
    except Exception as exc:  # Pillow raises several error types for bad images
        raise ServiceError("This image could not be opened. It may be damaged.", status_code=400) from exc


def _upright(original: Image.Image) -> Image.Image:
    """The picture as RGB on white, turned the way its EXIF orientation says."""
    upright = ImageOps.exif_transpose(original)
    if upright.mode in ("RGBA", "LA") or "transparency" in upright.info:
        rgba = upright.convert("RGBA")
        image = Image.new("RGB", rgba.size, (255, 255, 255))
        image.paste(rgba, mask=rgba.getchannel("A"))
        return image
    return upright.convert("RGB")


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
    boxes = [line.box for line in lines]
    rules = _rule_mask(pixels, boxes)  # table borders and separators: kept as they are

    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)  # 1 point = 1 pixel
    page.insert_image(page.rect, stream=_encode(image, "PNG"))

    # Cover every original line first, then write: a line's cover box (padded) must never
    # paint over a neighbour's translation that was already written
    jobs = []
    for line, text in zip(lines, translations):
        x0, y0, x1, y1 = line.box
        pad = max(1.0, (y1 - y0) * 0.08)
        box = pymupdf.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad) & page.rect
        if box.is_empty or box.width < 2 or box.height < 2:
            continue
        background, text_color = _pick_colors(pixels, box, rules)  # read from the untouched picture
        page.draw_rect(box, color=None, fill=background, overlay=True)
        jobs.append((box, text, text_color, y1 - y0))
    for box, text, text_color, letter_height in jobs:
        _write_fitted(page, _clear_of_rules(box, rules), text, text_color, letter_height=letter_height)

    pix = page.get_pixmap(dpi=72, alpha=False)
    doc.close()
    result = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
    if result.shape == pixels.shape:
        result[rules] = pixels[rules]  # lines the cover boxes painted over come back on top
    return Image.fromarray(result, "RGB")


def _write_fitted(page, box, text: str, color: Tuple[int, int, int], letter_height: float) -> None:
    """Write text inside the box, shrinking it to fit and centring it vertically.

    The font starts at the size of the original letters (the OCR line's height), so the
    translation is no taller than the text it replaces.
    """
    size = min(box.height * 0.9, max(1.0, letter_height) * 0.85)
    # scale_low=0 lets PyMuPDF shrink it only as much as needed to fit
    css = (
        "* { margin: 0; padding: 0; font-family: sans-serif; line-height: 1.1; white-space: nowrap; "
        f"font-size: {size:.1f}px; color: rgb{color}; }}"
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


def _pick_colors(pixels: np.ndarray, box, rules: np.ndarray) -> Tuple[Tuple[float, float, float], Tuple[int, int, int]]:
    """Background = the most common colour in and around the box; text = the colour most unlike it.

    Table lines are left out, and the most common colour (not the median) is used: a box
    edge running along a border or through thick letters otherwise gives a grey patch.
    """
    h, w, _ = pixels.shape
    ring = 3
    x0, y0 = max(int(box.x0) - ring, 0), max(int(box.y0) - ring, 0)
    x1, y1 = min(math.ceil(box.x1) + ring, w), min(math.ceil(box.y1) + ring, h)
    area = pixels[y0:y1, x0:x1].reshape(-1, 3).astype(float)
    keep = ~rules[y0:y1, x0:x1].reshape(-1)
    if keep.sum() >= max(10, len(area) // 10):
        area = area[keep]

    # most common colour, in buckets of 16 levels per channel; then the mean of that bucket
    buckets = (area // 16).astype(np.int32)
    keys = buckets[:, 0] * 256 + buckets[:, 1] * 16 + buckets[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    background = area[keys == values[np.argmax(counts)]].mean(axis=0)

    distance = np.linalg.norm(area - background, axis=1)
    ink = area[distance >= np.percentile(distance, 92)]
    text = np.median(ink, axis=0) if len(ink) else np.zeros(3)

    # Too little contrast: use black or white, whichever stands out from the background
    if np.linalg.norm(text - background) < 80:
        luminance = 0.299 * background[0] + 0.587 * background[1] + 0.114 * background[2]
        text = np.zeros(3) if luminance > 128 else np.full(3, 255.0)

    return tuple(background / 255.0), tuple(int(c) for c in text)


# ---------- table lines ----------

# A pixel is on a thin line when it differs by this much (0-255) from the pixels on both sides
LINE_CONTRAST = 35


def _rule_mask(pixels: np.ndarray, boxes) -> np.ndarray:
    """Pixels of the straight lines drawn in the picture (table borders, separators).

    A line is a thin stroke, darker or lighter than both its sides, that is long and runs
    past the text boxes: a letter's stroke (a Devanagari headline, an underline) stays
    inside its own line of text.
    """
    gray = (pixels[:, :, 0] * 0.299 + pixels[:, :, 1] * 0.587 + pixels[:, :, 2] * 0.114).astype(np.int16)
    h, w = gray.shape
    reach = max(3, round(min(h, w) / 800))  # lines up to about 2 * reach - 1 pixels thick
    heights = sorted(y1 - y0 for _, y0, _, y1 in boxes) or [20]
    text_height = heights[len(heights) // 2]
    boxes = [(int(x0), int(y0), math.ceil(x1), math.ceil(y1)) for x0, y0, x1, y1 in boxes]

    mask = np.zeros((h, w), dtype=bool)
    for axis in (0, 1):  # 0: horizontal lines (compared with the pixels above and below)
        thin = _thin_strokes(gray, reach, axis)
        length = max(20, int(text_height * (2 if axis == 0 else 1.5)))
        for fixed, start, end in _long_runs(thin, length, axis, gap=2 * reach + 2):
            if _inside_text(fixed, start, end, axis, boxes, text_height):
                continue
            if axis == 0:
                mask[max(0, fixed - reach + 1):fixed + reach, max(0, start - reach):end + reach] = True  # ends: corners
            else:
                mask[max(0, start - reach):end + reach, max(0, fixed - reach + 1):fixed + reach] = True
    return mask


def _clear_of_rules(box, rules: np.ndarray):
    """The part of the box between the lines drawn across it, round its middle.

    The text is written there, so a table border put back on top never cuts through it.
    """
    h, w = rules.shape
    x0, y0 = max(int(box.x0), 0), max(int(box.y0), 0)
    x1, y1 = min(math.ceil(box.x1), w), min(math.ceil(box.y1), h)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return box
    inside = rules[y0:y1, x0:x1]
    top, bottom = _band(inside.mean(axis=1) > 0.6, (y1 - y0) // 2)
    left, right = _band(inside.mean(axis=0) > 0.6, (x1 - x0) // 2)
    clear = pymupdf.Rect(x0 + left, y0 + top, x0 + right, y0 + bottom)
    # keep the box if the lines leave too little of it (OCR box drawn round a border)
    if clear.height < box.height * 0.5 or clear.width < box.width * 0.5:
        return box
    return clear


def _band(ruled: np.ndarray, middle: int) -> Tuple[int, int]:
    """(start, end) of the stretch without ruled positions that holds `middle` (or is nearest it)."""
    free = np.flatnonzero(~ruled)
    if len(free) == 0:
        return 0, len(ruled)
    centre = free[np.argmin(np.abs(free - middle))]
    start = centre
    while start > 0 and not ruled[start - 1]:
        start -= 1
    end = centre + 1
    while end < len(ruled) and not ruled[end]:
        end += 1
    return int(start), int(end)


def _thin_strokes(gray: np.ndarray, reach: int, axis: int) -> np.ndarray:
    """Pixels darker (or lighter) than the pixels `reach` away on both sides across `axis`."""
    before = np.roll(gray, reach, axis=axis)
    after = np.roll(gray, -reach, axis=axis)
    up, down = gray - before, gray - after
    thin = ((up > LINE_CONTRAST) & (down > LINE_CONTRAST)) | ((up < -LINE_CONTRAST) & (down < -LINE_CONTRAST))
    # np.roll wraps round: the outermost pixels have no real neighbours
    if axis == 0:
        thin[:reach], thin[-reach:] = False, False
    else:
        thin[:, :reach], thin[:, -reach:] = False, False
    return thin


def _long_runs(thin: np.ndarray, length: int, axis: int, gap: int):
    """(row or column, start, end) of each run of at least `length` pixels along the line's direction.

    Runs less than `gap` apart are joined: where two borders cross, the crossing pixels are
    not thin, and a border would otherwise break at every cell.
    """
    along = thin if axis == 0 else thin.T  # runs go along each row of `along`
    padded = np.pad(along, ((0, 0), (1, 1))).astype(np.int8)
    change = np.diff(padded, axis=1)
    starts = np.argwhere(change == 1)
    ends = np.argwhere(change == -1)
    current = None
    for (fixed, start), (_, end) in zip(starts.tolist(), ends.tolist()):
        if current and current[0] == fixed and start - current[2] <= gap:
            current[2] = end
            continue
        if current and current[2] - current[1] >= length:
            yield tuple(current)
        current = [fixed, start, end]
    if current and current[2] - current[1] >= length:
        yield tuple(current)


def _inside_text(fixed: int, start: int, end: int, axis: int, boxes, text_height: float) -> bool:
    """The run is a stroke of letters, not a border.

    Letters: the run fits inside one text box (a Devanagari headline, an underline), or it
    lies mostly on text and is short (strokes of two lines of text, one above the other).
    A border runs on past the text, or along a whole row or column of a tight table.
    """
    along = max(2, round(text_height * 0.25))   # letters may reach a little past their box
    across = max(2, round(text_height * 0.1))
    covered = np.zeros(end - start, dtype=bool)
    for x0, y0, x1, y1 in boxes:
        if axis == 0 and y0 - across <= fixed <= y1 + across:
            if x0 - along <= start and end <= x1 + along:
                return True
            covered[max(0, x0 - along - start):max(0, x1 + along - start)] = True
        elif axis == 1 and x0 - across <= fixed <= x1 + across:
            if y0 - along <= start and end <= y1 + along:
                return True
            covered[max(0, y0 - along - start):max(0, y1 + along - start)] = True
    return covered.mean() > 0.5 and end - start < text_height * 3

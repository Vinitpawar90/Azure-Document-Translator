"""Validates uploaded files: extension and size."""
import io
import zipfile
from pathlib import Path
from typing import Tuple

from fastapi import HTTPException

from app.config.settings import settings

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_EXTENSION = ".pdf"

# Formats accepted by Azure synchronous Document Translation (tested against the API).
# OpenDocument (.odt/.ods/.odp) is rejected by it, so it is not allowed.
DOCUMENT_TYPES = {
    ".txt": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".docx": DOCX_MIME,
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

# Images: text found by Azure AI Document Intelligence, translated, and drawn back onto the image
IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
}

# PDFs are translated in place by the app itself (pdf_inplace, scanned_pdf)
ALLOWED_TYPES = {**DOCUMENT_TYPES, PDF_EXTENSION: "application/pdf", **IMAGE_TYPES}


# Office files are zips: a small one can unpack to gigabytes and use up the server's memory
MAX_UNPACKED_BYTES = 400 * 1024 * 1024


def check_unpacked_size(content: bytes, extension: str) -> None:
    """Raise HTTPException when an Office file is unreasonably large once unpacked."""
    if extension not in (".docx", ".xlsx", ".pptx"):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            unpacked = sum(item.file_size for item in archive.infolist())
    except zipfile.BadZipFile:
        return  # damaged or password-protected: Azure's answer tells the user
    if unpacked > MAX_UNPACKED_BYTES:
        raise HTTPException(status_code=413, detail="This file is too large once unpacked. Split it and try again.")


def is_image(extension: str) -> bool:
    return extension in IMAGE_TYPES


def validate_file(filename: str, size_bytes: int) -> Tuple[str, str]:
    """Return (extension, mime_type) or raise HTTPException."""
    if not filename:
        raise HTTPException(status_code=400, detail="No file name provided.")

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_TYPES:
        allowed = ", ".join(sorted(ALLOWED_TYPES))
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{ext}'. Allowed: {allowed}",
        )

    if size_bytes == 0:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    max_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    if size_bytes > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File is too large. Maximum size is {settings.MAX_FILE_SIZE_MB} MB.",
        )

    return ext, ALLOWED_TYPES[ext]

"""OCR entry point: reads text in images with Azure AI Document Intelligence (Read model).

Used by image translation and by the fix for unreadable PDF lines.
"""
from typing import List

from app.config.settings import settings
from app.services.azure import azure_docintel_ocr
from app.services.azure.ocr_types import TextLine

__all__ = ["TextLine", "is_configured", "read_text_lines", "read_words"]


def is_configured() -> bool:
    return not settings.missing_docintel_values()


def read_text_lines(image_bytes: bytes) -> List[TextLine]:
    return azure_docintel_ocr.read_text_lines(image_bytes)


def read_words(image_bytes: bytes) -> List[TextLine]:
    return azure_docintel_ocr.read_words(image_bytes)

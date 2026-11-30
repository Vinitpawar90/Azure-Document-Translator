"""Finds the text in an image, and where it is, with Azure AI Document Intelligence.

Uses the prebuilt Read model (printed and handwritten text, including Hindi, Marathi and
other Devanagari scripts). Accepts JPEG, PNG, BMP, TIFF, HEIF and PDF.
Docs: https://learn.microsoft.com/azure/ai-services/document-intelligence/prebuilt/read
"""
import time
from typing import List

import requests

from app.config.settings import settings
from app.services.errors import ServiceError, azure_error_message, map_status, require_settings
from app.services.ocr_types import TextLine

SERVICE = "Azure AI Document Intelligence"
POLL_INTERVAL_SECONDS = 1.0
POLL_TIMEOUT_SECONDS = 120


def read_text_lines(image_bytes: bytes) -> List[TextLine]:
    """Every line of text on the first page, with its bounding box, in reading order."""
    return [_to_box(line) for line in _first_page(image_bytes).get("lines", [])]


def read_words(image_bytes: bytes) -> List[TextLine]:
    """Every word on the first page, with its bounding box."""
    return [_to_box(word) for word in _first_page(image_bytes).get("words", [])]


def _first_page(image_bytes: bytes) -> dict:
    require_settings(settings.missing_docintel_values(), f"{SERVICE} (needed for images)")
    headers = {"Ocp-Apim-Subscription-Key": settings.AZURE_DOCINTEL_KEY}

    # 1. Submit the image; Azure answers 202 with a URL to poll for the result
    try:
        response = requests.post(
            f"{settings.AZURE_DOCINTEL_ENDPOINT}/documentintelligence/documentModels/prebuilt-read:analyze",
            params={"api-version": settings.AZURE_DOCINTEL_API_VERSION, "pages": "1"},
            headers={**headers, "Content-Type": "application/octet-stream"},
            data=image_bytes,
            timeout=60,
        )
    except requests.RequestException as exc:
        raise ServiceError(f"Could not reach {SERVICE}: {exc}") from exc

    if response.status_code != 202:
        raise ServiceError(azure_error_message(response, SERVICE), status_code=map_status(response.status_code))

    operation_url = response.headers.get("Operation-Location")
    if not operation_url:
        raise ServiceError(f"{SERVICE} did not return an operation URL.")

    # 2. Poll until the text has been read
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_SECONDS)
        try:
            result = requests.get(operation_url, headers=headers, timeout=30)
        except requests.RequestException as exc:
            raise ServiceError(f"Could not reach {SERVICE}: {exc}") from exc

        if result.status_code != 200:
            raise ServiceError(azure_error_message(result, SERVICE), status_code=map_status(result.status_code))

        data = result.json()
        status = data.get("status")
        if status == "succeeded":
            pages = data.get("analyzeResult", {}).get("pages", [])
            return pages[0] if pages else {}
        if status == "failed":
            raise ServiceError(f"{SERVICE} could not read text from this image.", status_code=422)

    raise ServiceError(f"{SERVICE} took too long to read the image. Please try again.", status_code=504)


def _to_box(item: dict) -> TextLine:
    """A line or a word. polygon is 4 corner points [x1, y1, ..., x4, y4] in pixels for images."""
    points = item.get("polygon") or [0] * 8
    xs, ys = points[0::2], points[1::2]
    return TextLine(text=item.get("content", ""), box=(min(xs), min(ys), max(xs), max(ys)))

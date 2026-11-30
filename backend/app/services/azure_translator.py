"""Wrapper around the Azure Translator synchronous Document Translation API.

Docs: https://learn.microsoft.com/azure/ai-services/translator/document-translation/reference/translate-document
"""
from typing import Optional

import requests

from app.config.settings import settings
from app.services.errors import ServiceError, azure_error_message, map_status, require_settings


def translate_document(
    file_bytes: bytes,
    filename: str,
    mime_type: str,
    target_language: str,
    source_language: Optional[str] = None,
) -> bytes:
    """Send a document to Azure and return the translated document bytes."""
    require_settings(settings.missing_values(), "Azure Translator")

    url = f"{settings.AZURE_TRANSLATOR_ENDPOINT}/translator/document:translate"
    params = {
        "targetLanguage": target_language,
        "api-version": settings.AZURE_API_VERSION,
    }
    if source_language:
        params["sourceLanguage"] = source_language

    headers = {
        "Ocp-Apim-Subscription-Key": settings.AZURE_TRANSLATOR_KEY,
        "Ocp-Apim-Subscription-Region": settings.AZURE_TRANSLATOR_REGION,
    }
    files = {"document": (filename, file_bytes, mime_type)}

    try:
        response = requests.post(url, params=params, headers=headers, files=files, timeout=300)
    except requests.RequestException as exc:
        raise ServiceError(f"Could not reach Azure Translator: {exc}") from exc

    if response.status_code != 200:
        raise ServiceError(
            azure_error_message(response, "Azure Translator"),
            status_code=map_status(response.status_code),
        )

    return response.content

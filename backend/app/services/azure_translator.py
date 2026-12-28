"""Wrapper around the Azure Translator synchronous Document Translation API.

Docs: https://learn.microsoft.com/azure/ai-services/translator/document-translation/reference/translate-document
"""
import logging
from typing import Optional

import requests

from app.config.settings import settings
from app.services import azure_http, glossary
from app.services.errors import ServiceError, azure_error_message, map_status, require_settings

logger = logging.getLogger("uvicorn.error")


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
    terms = glossary.tsv()
    if terms:  # names in glossary.txt are kept as they are
        files["glossary"] = ("glossary.tsv", terms, "text/tab-separated-values")

    response = _post(url, params, headers, files)
    if response.status_code == 400 and "glossary" in files:
        # never let the glossary stop a translation
        logger.warning("Azure rejected the glossary (%s); translating without it", response.text[:300])
        del files["glossary"]
        response = _post(url, params, headers, files)

    if response.status_code != 200:
        raise ServiceError(
            azure_error_message(response, "Azure Translator"),
            status_code=map_status(response.status_code),
        )

    return response.content


def _post(url, params, headers, files) -> requests.Response:
    # files hold bytes, so the same upload can be sent again while Azure answers 429/503
    return azure_http.send("POST", url, service="Azure Translator",
                           params=params, headers=headers, files=files, timeout=300)

"""Translates short pieces of text with the Azure Translator Text API (v3.0).

Docs: https://learn.microsoft.com/azure/ai-services/translator/text-translation/reference/v3/translate
"""
from typing import List, Optional

import requests

from app.config.settings import settings
from app.services.errors import ServiceError, azure_error_message, map_status, require_settings

# Azure limits per request: 1000 array elements and 50,000 characters in total
MAX_ITEMS_PER_REQUEST = 1000
MAX_CHARS_PER_REQUEST = 45000


def translate_texts(texts: List[str], target_language: str, source_language: Optional[str] = None) -> List[str]:
    """Translate each text; the result has the same order and length as the input."""
    require_settings(settings.missing_values(), "Azure Translator")

    translations: List[str] = []
    for batch in _batches(texts):
        translations.extend(_translate_batch(batch, target_language, source_language))
    return translations


def _batches(texts: List[str]):
    batch: List[str] = []
    chars = 0
    for text in texts:
        if batch and (len(batch) >= MAX_ITEMS_PER_REQUEST or chars + len(text) > MAX_CHARS_PER_REQUEST):
            yield batch
            batch, chars = [], 0
        batch.append(text)
        chars += len(text)
    if batch:
        yield batch


def _translate_batch(texts: List[str], target_language: str, source_language: Optional[str]) -> List[str]:
    params = {"api-version": "3.0", "to": target_language}
    if source_language:
        params["from"] = source_language

    headers = {
        "Ocp-Apim-Subscription-Key": settings.AZURE_TRANSLATOR_KEY,
        "Ocp-Apim-Subscription-Region": settings.AZURE_TRANSLATOR_REGION,
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(
            settings.TEXT_TRANSLATE_URL,
            params=params,
            headers=headers,
            json=[{"Text": text} for text in texts],
            timeout=60,
        )
    except requests.RequestException as exc:
        raise ServiceError(f"Could not reach Azure Translator: {exc}") from exc

    if response.status_code != 200:
        raise ServiceError(
            azure_error_message(response, "Azure Translator"),
            status_code=map_status(response.status_code),
        )

    return [item["translations"][0]["text"] for item in response.json()]

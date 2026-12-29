"""Translates short pieces of text with the Azure Translator Text API (v3.0).

Docs: https://learn.microsoft.com/azure/ai-services/translator/text-translation/reference/v3/translate
"""
from typing import List, Optional

from app.config.settings import settings
from app.services import job
from app.services.text import glossary, leftover_english
from app.services.azure.azure_http import send
from app.services.errors import ServiceError, azure_error_message, map_status, require_settings

# Azure limits per request: 1000 array elements and 50,000 characters in total
MAX_ITEMS_PER_REQUEST = 1000
MAX_CHARS_PER_REQUEST = 45000


def translate_texts(texts: List[str], target_language: str, source_language: Optional[str] = None) -> List[str]:
    """Translate each text; the result has the same order and length as the input.

    Text Azure leaves in the original language (quoted titles, names of events, words in
    capitals) is sent again on its own and translated too (leftover_english)."""
    translations = _translate_all(texts, target_language, source_language)
    return leftover_english.finish_texts(
        translations, lambda pieces: _translate_all(pieces, target_language, source_language), target_language)


def finish_document(content: bytes, extension: str, target_language: str,
                    source_language: Optional[str] = None) -> bytes:
    """A file from Document Translation (Word, PowerPoint, Excel, text, web page), with the
    text it left in the original language translated. Other files come back unchanged."""
    def translate(pieces):
        return _translate_all(pieces, target_language, source_language)

    if extension in leftover_english.OFFICE_PARTS:
        return leftover_english.finish_office_file(content, extension, translate, target_language)
    return leftover_english.finish_text_file(content, extension, translate, target_language)


def _translate_all(texts: List[str], target_language: str, source_language: Optional[str] = None) -> List[str]:
    require_settings(settings.missing_values(), "Azure Translator")
    translations: List[str] = []
    for batch in _batches(texts):
        translations.extend(_translate_batch(batch, target_language, source_language))
    return translations


def _batches(texts: List[str]):
    batch: List[str] = []
    chars = 0
    for text in texts:
        # measured as it may be sent: the markup round glossary names counts towards the limit
        size = len(glossary.protect(text))
        if batch and (len(batch) >= MAX_ITEMS_PER_REQUEST or chars + size > MAX_CHARS_PER_REQUEST):
            yield batch
            batch, chars = [], 0
        batch.append(text)
        chars += size
    if batch:
        yield batch


def _translate_batch(texts: List[str], target_language: str, source_language: Optional[str]) -> List[str]:
    params = {"api-version": "3.0", "to": target_language}
    # Names in glossary.txt are protected with HTML markup, so send HTML when any is present
    as_html = any(glossary.has_terms(text) for text in texts)
    if as_html:
        params["textType"] = "html"
        texts = [glossary.protect(text) for text in texts]
    if source_language:
        params["from"] = source_language

    headers = {
        "Ocp-Apim-Subscription-Key": settings.AZURE_TRANSLATOR_KEY,
        "Ocp-Apim-Subscription-Region": settings.AZURE_TRANSLATOR_REGION,
        "Content-Type": "application/json",
    }

    response = send(
        "Azure Translator", "POST", settings.TEXT_TRANSLATE_URL,
        params=params,
        headers=headers,
        json=[{"Text": text} for text in texts],
        timeout=60,
    )

    if response.status_code != 200:
        raise ServiceError(
            azure_error_message(response, "Azure Translator"),
            status_code=map_status(response.status_code),
        )

    job.billed(text_characters=sum(len(text) for text in texts))
    results = [item["translations"][0]["text"] for item in response.json()]
    return [glossary.restore(text) for text in results] if as_html else results

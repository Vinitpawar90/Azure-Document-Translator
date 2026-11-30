"""Fetches the list of languages Azure Translator supports."""
from typing import List, Optional

import requests

from app.config.settings import settings
from app.models.schemas import Language

FALLBACK_LANGUAGES = [
    Language(code="en", name="English", native_name="English"),
    Language(code="hi", name="Hindi", native_name="हिन्दी"),
    Language(code="mr", name="Marathi", native_name="मराठी"),
    Language(code="gu", name="Gujarati", native_name="ગુજરાતી"),
    Language(code="es", name="Spanish", native_name="Español"),
    Language(code="fr", name="French", native_name="Français"),
    Language(code="de", name="German", native_name="Deutsch"),
    Language(code="ja", name="Japanese", native_name="日本語"),
    Language(code="zh-Hans", name="Chinese Simplified", native_name="中文 (简体)"),
    Language(code="ar", name="Arabic", native_name="العربية"),
]

_cache: Optional[List[Language]] = None


def get_supported_languages() -> List[Language]:
    """Return languages from Azure (cached); fall back to a short list if offline."""
    global _cache
    if _cache is not None:
        return _cache

    try:
        response = requests.get(
            settings.LANGUAGES_URL,
            params={"api-version": "3.0", "scope": "translation"},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json().get("translation", {})
    except (requests.RequestException, ValueError):
        return FALLBACK_LANGUAGES  # not cached, so the next request retries

    languages = [
        Language(code=code, name=info.get("name", code), native_name=info.get("nativeName", ""))
        for code, info in data.items()
    ]
    _cache = sorted(languages, key=lambda lang: lang.name)
    return _cache

"""Fetches the list of languages Azure Translator supports."""
from typing import List, Optional

import requests

from app.config.settings import settings
from app.models.schemas import Language

# Only the languages of India are offered (plus English, to translate to and from).
# Azure's codes: the 22 languages of the Eighth Schedule, then Bhojpuri and Mizo.
INDIAN_LANGUAGES = {
    "as", "bn", "brx", "doi", "gu", "hi", "kn", "ks", "gom", "mai", "ml", "mni",
    "mr", "ne", "or", "pa", "sa", "sat", "sd", "ta", "te", "ur",
    "bho", "lus",
}
OFFERED_LANGUAGES = INDIAN_LANGUAGES | {"en"}

FALLBACK_LANGUAGES = [
    Language(code="en", name="English", native_name="English"),
    Language(code="hi", name="Hindi", native_name="हिन्दी"),
    Language(code="mr", name="Marathi", native_name="मराठी"),
    Language(code="gu", name="Gujarati", native_name="ગુજરાતી"),
    Language(code="bn", name="Bangla", native_name="বাংলা"),
    Language(code="ta", name="Tamil", native_name="தமிழ்"),
    Language(code="te", name="Telugu", native_name="తెలుగు"),
    Language(code="kn", name="Kannada", native_name="ಕನ್ನಡ"),
    Language(code="ml", name="Malayalam", native_name="മലയാളം"),
    Language(code="pa", name="Punjabi", native_name="ਪੰਜਾਬੀ"),
    Language(code="or", name="Odia", native_name="ଓଡ଼ିଆ"),
    Language(code="ur", name="Urdu", native_name="اردو"),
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
        if code in OFFERED_LANGUAGES
    ]
    _cache = sorted(languages, key=lambda lang: lang.name)
    return _cache

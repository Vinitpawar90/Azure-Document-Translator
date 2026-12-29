from fastapi import APIRouter

from app.models.schemas import LanguagesResponse
from app.services.azure.language_service import get_supported_languages

router = APIRouter(tags=["languages"])


@router.get("/languages", response_model=LanguagesResponse)
def list_languages():
    return LanguagesResponse(languages=get_supported_languages())

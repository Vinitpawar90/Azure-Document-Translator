"""Pydantic models for API responses."""
from typing import List

from pydantic import BaseModel


class Language(BaseModel):
    code: str
    name: str
    native_name: str


class LanguagesResponse(BaseModel):
    languages: List[Language]


class HealthResponse(BaseModel):
    status: str
    azure_configured: bool
    document_intelligence_configured: bool
    database_ready: bool

"""Application settings loaded from backend/.env."""
import os
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIR / ".env")


def _is_unset(value: str) -> bool:
    # Empty, or still the example value from .env.example
    return not value or "your-" in value


def _default_data_dir() -> Path:
    # D: has the free space on this machine; fall back to backend/data elsewhere
    drive_d = Path("D:/")
    return drive_d / "translator-data" if drive_d.exists() else BACKEND_DIR / "data"


class Settings:
    # --- Azure Translator (documents + text) ---
    AZURE_TRANSLATOR_KEY: str = os.getenv("AZURE_TRANSLATOR_KEY", "")
    AZURE_TRANSLATOR_REGION: str = os.getenv("AZURE_TRANSLATOR_REGION", "")
    AZURE_TRANSLATOR_ENDPOINT: str = os.getenv("AZURE_TRANSLATOR_ENDPOINT", "").rstrip("/")
    AZURE_API_VERSION: str = os.getenv("AZURE_API_VERSION", "2024-05-01")

    # Global Translator endpoints (work with the same key + region)
    TEXT_TRANSLATE_URL: str = "https://api.cognitive.microsofttranslator.com/translate"
    LANGUAGES_URL: str = "https://api.cognitive.microsofttranslator.com/languages"

    # --- Azure AI Document Intelligence: OCR (text in images and in unreadable PDF lines) ---
    AZURE_DOCINTEL_KEY: str = os.getenv("AZURE_DOCINTEL_KEY", "")
    AZURE_DOCINTEL_ENDPOINT: str = os.getenv("AZURE_DOCINTEL_ENDPOINT", "").rstrip("/")
    AZURE_DOCINTEL_API_VERSION: str = os.getenv("AZURE_DOCINTEL_API_VERSION", "2024-11-30")

    FRONTEND_ORIGIN: str = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
    MAX_FILE_SIZE_MB: int = int(os.getenv("MAX_FILE_SIZE_MB", "10"))

    # --- Database: PostgreSQL (history, usage & cost, audit log, feedback) ---
    # e.g. postgresql://postgres:<password>@localhost:5432/azure_translator
    DATABASE_URL: str = os.getenv("DATABASE_URL", "").strip()

    # --- Saved files (uploads, translations, feedback screenshots) ---
    # Azure Blob Storage when the connection string is set; otherwise the local folder below.
    AZURE_STORAGE_CONNECTION_STRING: str = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "").strip()
    AZURE_STORAGE_CONTAINER: str = os.getenv("AZURE_STORAGE_CONTAINER", "translator-files").strip() or "translator-files"
    DATA_DIR: Path = Path(os.getenv("DATA_DIR") or _default_data_dir())
    FILES_DIR: Path = DATA_DIR / "files"
    # Saved files are deleted after this many days (0 = keep forever). The history
    # record and its usage numbers are kept.
    FILE_RETENTION_DAYS: int = int(os.getenv("FILE_RETENTION_DAYS", "30"))
    # What each user may spend on Azure per month, in ₹ including GST (0 = no limit). Users see it
    # only as a percentage used, in the sidebar; the amount never leaves the server.
    MONTHLY_COST_LIMIT_INR: float = float(os.getenv("MONTHLY_COST_LIMIT_INR", "100"))
    # Pages each browser may translate per month, shown on the Usage page (0 = no limit).
    # Translations are refused once it is reached (services/limits.py).
    MONTHLY_PAGE_LIMIT: int = int(os.getenv("MONTHLY_PAGE_LIMIT", "0"))
    # Pages the whole server may translate per day, everyone together (0 = no limit).
    DAILY_PAGE_LIMIT_TOTAL: int = int(os.getenv("DAILY_PAGE_LIMIT_TOTAL", "0"))
    # Translations started per hour (0 = no limit). An office often shares one address.
    TRANSLATIONS_PER_HOUR_BROWSER: int = int(os.getenv("TRANSLATIONS_PER_HOUR_BROWSER", "60"))
    TRANSLATIONS_PER_HOUR_ADDRESS: int = int(os.getenv("TRANSLATIONS_PER_HOUR_ADDRESS", "300"))
    # Feedback screenshots are deleted after this many days (0 = keep forever).
    FEEDBACK_RETENTION_DAYS: int = int(os.getenv("FEEDBACK_RETENTION_DAYS", "0"))

    @staticmethod
    def _missing(values: Dict[str, str]) -> List[str]:
        return [name for name, value in values.items() if _is_unset(value)]

    def missing_values(self) -> List[str]:
        """Translator settings that are not filled in yet."""
        return self._missing({
            "AZURE_TRANSLATOR_KEY": self.AZURE_TRANSLATOR_KEY,
            "AZURE_TRANSLATOR_REGION": self.AZURE_TRANSLATOR_REGION,
            "AZURE_TRANSLATOR_ENDPOINT": self.AZURE_TRANSLATOR_ENDPOINT,
        })

    def missing_docintel_values(self) -> List[str]:
        """Document Intelligence settings that are not filled in yet."""
        return self._missing({
            "AZURE_DOCINTEL_KEY": self.AZURE_DOCINTEL_KEY,
            "AZURE_DOCINTEL_ENDPOINT": self.AZURE_DOCINTEL_ENDPOINT,
        })


settings = Settings()

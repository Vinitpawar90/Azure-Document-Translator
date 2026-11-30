"""Translation records: saved after every attempt; used for history and usage."""
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.config.settings import settings
from app.database.db import get_connection, utc_now
from app.services import file_store

logger = logging.getLogger("uvicorn.error")

# Columns the history page needs (no internal paths)
_PUBLIC_COLUMNS = """id, created_at, status, original_name, original_type, original_size,
    output_name, output_type, output_size, source_language, target_language, pages,
    duration_ms, error_message,
    (output_path IS NOT NULL AND files_deleted_at IS NULL) AS files_available,
    (original_path IS NOT NULL AND files_deleted_at IS NULL) AS original_available"""


@dataclass
class TranslationRecord:
    client_id: Optional[str]
    original_name: str
    original_type: Optional[str]
    original_size: int
    source_language: Optional[str]
    target_language: str
    status: str = "success"
    output_name: Optional[str] = None
    output_type: Optional[str] = None
    output_mime: Optional[str] = None
    pages: Optional[int] = None
    characters: int = 0
    images: int = 0
    cost_inr: float = 0.0
    duration_ms: Optional[int] = None
    error_message: Optional[str] = None


def new_id() -> str:
    return uuid.uuid4().hex


def save(translation_id: str, record: TranslationRecord,
         original: Optional[bytes] = None, translated: Optional[bytes] = None) -> None:
    """Store the record, and the files for a successful translation."""
    original_path = output_path = None
    output_size = len(translated) if translated is not None else None
    if record.status == "success" and original is not None and translated is not None:
        try:
            original_path = file_store.save(translation_id, "original", record.original_type or "", original)
            output_path = file_store.save(translation_id, "translated", record.output_type or "", translated)
        except OSError:
            # Out of disk space, etc.: keep the record (usage) without the files
            logger.exception("Could not save files for translation %s", translation_id)
            file_store.delete_all(translation_id)
            original_path = output_path = None

    with get_connection() as conn:
        conn.execute(
            """INSERT INTO translations (
                   id, client_id, created_at, status, original_name, original_type, original_size,
                   output_name, output_type, output_mime, output_size, source_language,
                   target_language, pages, characters, images, cost_inr, duration_ms,
                   error_message, original_path, output_path)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (translation_id, record.client_id, utc_now(), record.status, record.original_name,
             record.original_type, record.original_size, record.output_name, record.output_type,
             record.output_mime, output_size, record.source_language, record.target_language,
             record.pages, record.characters, record.images, record.cost_inr, record.duration_ms,
             record.error_message, original_path, output_path),
        )


def list_for_client(client_id: Optional[str], limit: int = 50, offset: int = 0) -> dict:
    if not client_id:
        return {"items": [], "total": 0}
    with get_connection() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM translations WHERE client_id = ? AND hidden_at IS NULL", (client_id,)
        ).fetchone()[0]
        rows = conn.execute(
            f"""SELECT {_PUBLIC_COLUMNS} FROM translations
                WHERE client_id = ? AND hidden_at IS NULL
                ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?""",
            (client_id, limit, offset),
        ).fetchall()
    return {"items": [_public(row) for row in rows], "total": total}


def get_for_client(translation_id: str, client_id: Optional[str]) -> Optional[dict]:
    """The full record, only if it belongs to this browser and is still in its history."""
    if not client_id:
        return None
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM translations WHERE id = ? AND client_id = ? AND hidden_at IS NULL",
            (translation_id, client_id),
        ).fetchone()
    return dict(row) if row else None


def hide(translation_id: str, client_id: Optional[str]) -> bool:
    """Remove from history and delete its files. The usage numbers are kept."""
    if not client_id:
        return False
    now = utc_now()
    with get_connection() as conn:
        changed = conn.execute(
            """UPDATE translations SET hidden_at = ?, files_deleted_at = COALESCE(files_deleted_at, ?)
               WHERE id = ? AND client_id = ? AND hidden_at IS NULL""",
            (now, now, translation_id, client_id),
        ).rowcount
    if changed:
        file_store.delete_all(translation_id)
    return bool(changed)


def clear_for_client(client_id: Optional[str]) -> int:
    if not client_id:
        return 0
    now = utc_now()
    with get_connection() as conn:
        ids = [row[0] for row in conn.execute(
            "SELECT id FROM translations WHERE client_id = ? AND hidden_at IS NULL", (client_id,)
        )]
        conn.execute(
            """UPDATE translations SET hidden_at = ?, files_deleted_at = COALESCE(files_deleted_at, ?)
               WHERE client_id = ? AND hidden_at IS NULL""",
            (now, now, client_id),
        )
    for translation_id in ids:
        file_store.delete_all(translation_id)
    return len(ids)


def delete_expired_files() -> int:
    """Delete saved files older than FILE_RETENTION_DAYS. Returns how many were removed."""
    days = settings.FILE_RETENTION_DAYS
    if days <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_connection() as conn:
        ids = [row[0] for row in conn.execute(
            """SELECT id FROM translations
               WHERE files_deleted_at IS NULL AND output_path IS NOT NULL AND created_at < ?""",
            (cutoff,),
        )]
        if ids:
            conn.executemany(
                "UPDATE translations SET files_deleted_at = ? WHERE id = ?",
                [(utc_now(), translation_id) for translation_id in ids],
            )
    for translation_id in ids:
        file_store.delete_all(translation_id)
    return len(ids)


def _public(row) -> dict:
    item = dict(row)
    item["files_available"] = bool(item["files_available"])
    item["original_available"] = bool(item["original_available"])
    return item

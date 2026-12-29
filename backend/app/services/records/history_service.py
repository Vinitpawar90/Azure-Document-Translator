"""Translation records: saved after every attempt; used for history and usage."""
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from app.config.settings import settings
from app.database.db import get_connection, utc_now
from app.services.records import file_store

logger = logging.getLogger("uvicorn.error")

# Columns the history page needs (no internal paths)
_PUBLIC_COLUMNS = """id, created_at, status, original_name, original_type, original_size,
    output_name, output_type, output_size, source_language, target_language, pages, scanned_pages,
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
    scanned_pages: Optional[int] = None
    characters: int = 0
    images: int = 0
    cost_inr: float = 0.0
    duration_ms: Optional[int] = None
    error_message: Optional[str] = None
    words: Optional[int] = None               # words in the translated file (quality_check)
    untranslated_words: Optional[int] = None  # of them, left in the original language
    pictures_translated: Optional[int] = None
    pictures_skipped: Optional[int] = None
    untranslated_phrases: Optional[Dict[str, int]] = None  # phrase -> times (not a column)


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
        except Exception:
            # Out of disk space, Blob Storage unreachable, etc.: keep the record (usage) without the files
            logger.exception("Could not save files for translation %s", translation_id)
            file_store.delete_all(translation_id)
            original_path = output_path = None

    try:
        _insert(translation_id, record, output_size, original_path, output_path)
    except Exception:
        if original_path or output_path:
            file_store.delete_all(translation_id)  # no record: nothing would ever clean these up
        raise


def _insert(translation_id: str, record: TranslationRecord, output_size: Optional[int],
            original_path: Optional[str], output_path: Optional[str]) -> None:
    now = utc_now()
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO translations (
                   id, client_id, created_at, status, original_name, original_type, original_size,
                   output_name, output_type, output_mime, output_size, source_language,
                   target_language, pages, scanned_pages, characters, images, cost_inr, duration_ms,
                   error_message, original_path, output_path,
                   words, untranslated_words, pictures_translated, pictures_skipped)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                       %s, %s, %s, %s)""",
            (translation_id, record.client_id, now, record.status, record.original_name,
             record.original_type, record.original_size, record.output_name, record.output_type,
             record.output_mime, output_size, record.source_language, record.target_language,
             record.pages, record.scanned_pages, record.characters, record.images, record.cost_inr, record.duration_ms,
             record.error_message, original_path, output_path,
             record.words, record.untranslated_words, record.pictures_translated, record.pictures_skipped),
        )
        if record.untranslated_phrases:
            with conn.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO untranslated_phrases (translation_id, phrase, occurrences, target_language,
                                                         created_at)
                       VALUES (%s, %s, %s, %s, %s)""",
                    [(translation_id, phrase, times, record.target_language, now)
                     for phrase, times in record.untranslated_phrases.items()],
                )


# Status filter of the history page -> SQL condition
_STATUS_FILTERS = {
    "done": "status = 'success' AND output_path IS NOT NULL AND files_deleted_at IS NULL",
    "expired": "status = 'success' AND (output_path IS NULL OR files_deleted_at IS NOT NULL)",
    "failed": "status = 'failed'",
}


def list_for_client(client_id: Optional[str], limit: int = 50, offset: int = 0, *,
                    search: str = "", days: Optional[int] = None, language: str = "",
                    status: str = "") -> dict:
    """One page of this browser's history, newest first, with optional filters.

    Also returns, for the whole history (no filters): `all_total`, and `languages`, every
    target language used, for the filter list.
    """
    if not client_id:
        return {"items": [], "total": 0, "all_total": 0, "languages": []}

    where, params = ["client_id = %s", "hidden_at IS NULL"], [client_id]
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("original_name ILIKE %s ESCAPE '\\'")
        params.append(f"%{escaped}%")
    if days:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        where.append("created_at >= %s")
        params.append(cutoff)
    if language:
        where.append("target_language = %s")
        params.append(language)
    if status in _STATUS_FILTERS:
        where.append(f"({_STATUS_FILTERS[status]})")
    condition = " AND ".join(where)

    with get_connection() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM translations WHERE {condition}", params).fetchone()[0]
        rows = conn.execute(
            f"""SELECT {_PUBLIC_COLUMNS} FROM translations WHERE {condition}
                ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
            (*params, limit, offset),
        ).fetchall()
        all_total = conn.execute(
            "SELECT COUNT(*) FROM translations WHERE client_id = %s AND hidden_at IS NULL", (client_id,)
        ).fetchone()[0]
        languages = [row[0] for row in conn.execute(
            """SELECT DISTINCT target_language FROM translations
               WHERE client_id = %s AND hidden_at IS NULL ORDER BY target_language""",
            (client_id,),
        )]
    return {"items": [_public(row) for row in rows], "total": total, "all_total": all_total,
            "languages": languages}


def get_for_client(translation_id: str, client_id: Optional[str]) -> Optional[dict]:
    """The full record, only if it belongs to this browser and is still in its history."""
    if not client_id:
        return None
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM translations WHERE id = %s AND client_id = %s AND hidden_at IS NULL",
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
            """UPDATE translations SET hidden_at = %s, files_deleted_at = COALESCE(files_deleted_at, %s)
               WHERE id = %s AND client_id = %s AND hidden_at IS NULL""",
            (now, now, translation_id, client_id),
        ).rowcount
        if changed:
            _queue_deletion(conn, [translation_id])
    if changed:
        _delete_files([translation_id])
    return bool(changed)


def clear_for_client(client_id: Optional[str]) -> int:
    if not client_id:
        return 0
    now = utc_now()
    with get_connection() as conn:
        ids = [row[0] for row in conn.execute(
            "SELECT id FROM translations WHERE client_id = %s AND hidden_at IS NULL", (client_id,)
        )]
        conn.execute(
            """UPDATE translations SET hidden_at = %s, files_deleted_at = COALESCE(files_deleted_at, %s)
               WHERE client_id = %s AND hidden_at IS NULL""",
            (now, now, client_id),
        )
        _queue_deletion(conn, ids)
    _delete_files(ids)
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
               WHERE files_deleted_at IS NULL AND output_path IS NOT NULL AND created_at < %s""",
            (cutoff,),
        )]
        if ids:
            conn.execute(
                "UPDATE translations SET files_deleted_at = %s WHERE id = ANY(%s)",
                (utc_now(), ids),
            )
            _queue_deletion(conn, ids)
    _delete_files(ids)
    return len(ids)


# ---------- deleting files: noted in the database first, so a failed delete is tried again ----------

def _queue_deletion(conn, ids: List[str]) -> None:
    with conn.cursor() as cursor:
        cursor.executemany("INSERT INTO pending_deletions (translation_id, created_at) VALUES (%s, %s)"
                           " ON CONFLICT DO NOTHING", [(translation_id, utc_now()) for translation_id in ids])


def _delete_files(ids: List[str]) -> None:
    deleted = [translation_id for translation_id in ids if file_store.delete_all(translation_id)]
    if deleted:
        with get_connection() as conn:
            conn.execute("DELETE FROM pending_deletions WHERE translation_id = ANY(%s)", (deleted,))


def retry_deletions() -> None:
    """Delete the files that could not be deleted before (storage unreachable, file in use)."""
    with get_connection() as conn:
        ids = [row[0] for row in conn.execute("SELECT translation_id FROM pending_deletions")]
    _delete_files(ids)


def _public(row) -> dict:
    item = dict(row)
    item["files_available"] = bool(item["files_available"])
    item["original_available"] = bool(item["original_available"])
    return item

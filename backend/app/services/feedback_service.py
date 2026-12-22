"""Stores feedback sent from the app ("Send feedback"). Readable only in the database
(table feedback, view report_feedback); screenshots are saved as feedback/<id>.png (see file_store)."""
import uuid
from typing import Optional

from app.database.db import get_connection, utc_now
from app.services import file_store

MAX_MESSAGE_CHARS = 5000
MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024
SCREENSHOT_TYPES = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg"}  # file signature -> extension


def screenshot_extension(data: bytes) -> Optional[str]:
    """.png / .jpg if the bytes really are a PNG or JPEG picture, else None."""
    for signature, extension in SCREENSHOT_TYPES.items():
        if data.startswith(signature):
            return extension
    return None


def save(message: str, page: Optional[str], screenshot: Optional[bytes], client_id: Optional[str],
         ip_address: Optional[str], user_agent: Optional[str], translation_id: Optional[str] = None) -> str:
    """Store the feedback. translation_id: the translation on screen, kept only if it is this
    browser's own (its files are then listed with the feedback in report_feedback)."""
    feedback_id = uuid.uuid4().hex
    screenshot_path = None
    if screenshot:
        screenshot_path = file_store.save_as(f"feedback/{feedback_id}{screenshot_extension(screenshot)}", screenshot)

    with get_connection() as conn:
        if translation_id:
            owned = conn.execute("SELECT 1 FROM translations WHERE id = %s AND client_id = %s",
                                 (translation_id, client_id)).fetchone()
            translation_id = translation_id if owned else None
        conn.execute(
            """INSERT INTO feedback (id, created_at, client_id, message, page, screenshot_path,
                                     ip_address, user_agent, translation_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (feedback_id, utc_now(), client_id, message, page, screenshot_path, ip_address, user_agent,
             translation_id),
        )
    return feedback_id

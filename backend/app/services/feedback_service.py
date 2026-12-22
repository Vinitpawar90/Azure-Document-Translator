"""Stores feedback sent from the app ("Send feedback"). Readable only in the database
(table feedback, view report_feedback); screenshots are saved in FILES_DIR/feedback/."""
import uuid
from typing import Optional

from app.config.settings import settings
from app.database.db import get_connection, utc_now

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
         ip_address: Optional[str], user_agent: Optional[str]) -> str:
    feedback_id = uuid.uuid4().hex
    screenshot_path = None
    if screenshot:
        relative = f"feedback/{feedback_id}{screenshot_extension(screenshot)}"
        target = settings.FILES_DIR / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(screenshot)
        screenshot_path = relative

    with get_connection() as conn:
        conn.execute(
            """INSERT INTO feedback (id, created_at, client_id, message, page, screenshot_path,
                                     ip_address, user_agent)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (feedback_id, utc_now(), client_id, message, page, screenshot_path, ip_address, user_agent),
        )
    return feedback_id

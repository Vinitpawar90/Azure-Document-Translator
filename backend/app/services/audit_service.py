"""Audit log: who did what and when. Never stores document content.

Actions: translate, translate_failed, download, history_delete, history_clear, feedback
Readable only in the database (table audit_log, view report_audit_log), not in the UI.
"""
import json
import logging
from typing import Optional

from fastapi import Request

from app.database.db import get_connection, utc_now
from app.utils.client import client_id_from

logger = logging.getLogger("uvicorn.error")


def log(action: str, request: Optional[Request] = None, translation_id: Optional[str] = None, **details) -> None:
    """Write one audit entry. A failure here is logged, never shown to the user."""
    client_id = ip_address = user_agent = None
    if request is not None:
        client_id = client_id_from(request)
        ip_address = request.client.host if request.client else None
        user_agent = (request.headers.get("user-agent") or "")[:300] or None
    try:
        with get_connection() as conn:
            conn.execute(
                """INSERT INTO audit_log (created_at, action, client_id, ip_address, user_agent,
                                          translation_id, details)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (utc_now(), action, client_id, ip_address, user_agent, translation_id,
                 json.dumps(details, ensure_ascii=False) if details else None),
            )
    except Exception:
        logger.exception("Could not write audit entry '%s'", action)

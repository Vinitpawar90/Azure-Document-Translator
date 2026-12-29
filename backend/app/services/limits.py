"""Limits on how much may be translated, since every translation is paid for.

- translations per hour, per browser and per address (counted in memory, per server process);
- pages per month per browser, and pages per day for the whole server (counted in the database).
Each is set in backend/.env; 0 turns it off. Browser ids are easy to change, so only the
address and whole-server limits hold against someone determined: real control needs logins.
"""
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, Optional

from app.config.settings import settings
from app.database.db import get_connection
from app.services.errors import ServiceError

HOUR = 3600
INDIA = timedelta(minutes=330)  # days and months start at midnight in India

_recent: Dict[str, Deque[float]] = {}
_lock = threading.Lock()


def check(client_id: Optional[str], address: Optional[str]) -> None:
    """Raise ServiceError (429) when a limit is reached. Call before a translation starts."""
    _check_pages(client_id)
    _check_rate({f"browser {client_id}": settings.TRANSLATIONS_PER_HOUR_BROWSER if client_id else 0,
                 f"address {address}": settings.TRANSLATIONS_PER_HOUR_ADDRESS if address else 0})


def _check_rate(limits: Dict[str, int]) -> None:
    now = time.monotonic()
    with _lock:
        for key in [key for key, times in _recent.items() if times[-1] <= now - HOUR]:
            del _recent[key]
        limits = {key: limit for key, limit in limits.items() if limit > 0}
        for key, limit in limits.items():
            times = _recent.get(key, deque())
            while times and times[0] <= now - HOUR:
                times.popleft()
            if len(times) >= limit:
                minutes = max(1, round((times[0] + HOUR - now) / 60))
                raise ServiceError(f"Too many translations in the last hour. Please try again in about "
                                   f"{minutes} minute(s).", status_code=429)
        for key in limits:
            _recent.setdefault(key, deque()).append(now)


def _check_pages(client_id: Optional[str]) -> None:
    monthly, daily = settings.MONTHLY_PAGE_LIMIT, settings.DAILY_PAGE_LIMIT_TOTAL
    if monthly <= 0 and daily <= 0:
        return
    if monthly > 0 and not client_id:
        raise ServiceError("Please open the app in a browser to translate.", status_code=400)
    today = (datetime.now(timezone.utc) + INDIA).replace(hour=0, minute=0, second=0, microsecond=0)
    if monthly > 0 and _pages_since(today.replace(day=1) - INDIA, client_id) >= monthly:
        raise ServiceError(f"You have reached this month's limit of {monthly} pages.", status_code=429)
    if daily > 0 and _pages_since(today - INDIA) >= daily:
        raise ServiceError("Today's translation limit for this app has been reached. Please try again tomorrow.",
                           status_code=429)


def _pages_since(start: datetime, client_id: Optional[str] = None) -> int:
    query = "SELECT COALESCE(SUM(pages), 0) FROM translations WHERE status = 'success' AND created_at >= %s"
    values = [start.strftime("%Y-%m-%dT%H:%M:%SZ")]
    if client_id:
        query, values = query + " AND client_id = %s", [*values, client_id]
    with get_connection() as conn:
        return conn.execute(query, values).fetchone()[0]

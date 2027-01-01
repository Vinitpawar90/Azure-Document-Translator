"""Limits on how much may be translated, since every translation is paid for.

- ₹ per month per user (MONTHLY_COST_LIMIT_INR, including GST), shown to them only as a percentage;
- translations per hour, per browser and per address (counted in memory, per server process);
- pages per month per browser, and pages per day for the whole server (counted in the database).
Each is set in backend/.env; 0 turns it off. Browser ids are easy to change, so only the
address and whole-server limits hold against someone determined: real control needs logins.
"""
import math
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, Optional

from app.config.settings import settings
from app.database.db import get_connection
from app.services.errors import ServiceError
from app.services.records.usage_service import estimate_file_cost

HOUR = 3600
GST = 1.18  # saved costs exclude it
INDIA = timedelta(minutes=330)  # days and months start at midnight in India

_recent: Dict[str, Deque[float]] = {}
_lock = threading.Lock()


def check(client_id: Optional[str], address: Optional[str]) -> None:
    """Raise ServiceError (429) when a limit is reached. Call before a translation starts."""
    _check_spending(client_id)
    _check_pages(client_id)
    _check_rate({f"browser {client_id}": settings.TRANSLATIONS_PER_HOUR_BROWSER if client_id else 0,
                 f"address {address}": settings.TRANSLATIONS_PER_HOUR_ADDRESS if address else 0})


def check_file(client_id: Optional[str], content: bytes, extension: str) -> None:
    """Refuse a file that costs more than the user has left, before Azure is paid for any of it.

    The cost is an estimate (text inside a document's pictures is not known yet), so a month
    can end slightly over the limit."""
    limit = settings.MONTHLY_COST_LIMIT_INR
    if limit <= 0:
        return
    needed = estimate_file_cost(content, extension) * GST
    spent = _spent_this_month(client_id)
    if needed <= limit - spent:
        return
    if needed > limit:
        raise ServiceError("This file is too large for the monthly limit. Please split it into smaller files.",
                           status_code=429)
    raise ServiceError(f"This file needs about {math.ceil(needed / limit * 100)}% of your monthly limit, but you have "
                       f"already used {_used_percent(spent, limit)}%. {_resets_text()}", status_code=429)


def monthly_allowance(client_id: Optional[str]) -> dict:
    """What the sidebar shows: a percentage and a date, never the amount."""
    limit = settings.MONTHLY_COST_LIMIT_INR
    if limit <= 0:
        return {"enabled": False, "used_percent": None, "resets_on": None}
    spent = _spent_this_month(client_id) if client_id else 0.0
    return {"enabled": True, "used_percent": _used_percent(spent, limit),
            "resets_on": _next_month().strftime("%Y-%m-%d")}


def _check_spending(client_id: Optional[str]) -> None:
    limit = settings.MONTHLY_COST_LIMIT_INR
    if limit <= 0:
        return
    if not client_id:
        raise ServiceError("Please open the app in a browser to translate.", status_code=400)
    if _spent_this_month(client_id) >= limit:
        raise ServiceError(f"You have used all of this month's limit. {_resets_text()}", status_code=429)


def _used_percent(spent: float, limit: float) -> int:
    """Rounded up, but 100 only when nothing is left."""
    return 100 if spent >= limit else min(99, math.ceil(spent / limit * 100))


def _today() -> datetime:
    return (datetime.now(timezone.utc) + INDIA).replace(hour=0, minute=0, second=0, microsecond=0)


def _next_month() -> datetime:
    return (_today().replace(day=28) + timedelta(days=4)).replace(day=1)


def _resets_text() -> str:
    day = _next_month()
    return f"It resets on {day.day} {day:%B}."


def _spent_this_month(client_id: Optional[str]) -> float:
    """₹ including GST. Failed translations count when Azure charged for them."""
    start = _today().replace(day=1) - INDIA
    with get_connection() as conn:
        total = conn.execute("SELECT COALESCE(SUM(cost_inr), 0) FROM translations WHERE client_id = %s AND created_at >= %s",
                             (client_id, start.strftime("%Y-%m-%dT%H:%M:%SZ"))).fetchone()[0]
    return total * GST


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
    today = _today()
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

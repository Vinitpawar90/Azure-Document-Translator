"""The Usage page: one browser's own translation numbers for a month.

Counts only. Cost stays out of the API: it is read by opening the database file.
Rows removed from History still count, so deleting them does not reset the month.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app.database.db import get_connection


def _month_bounds(month: str, tz_minutes: int) -> tuple[str, str, str]:
    """UTC start/end of `month` (YYYY-MM) in the browser's time zone, and the previous month's start."""
    first = datetime.strptime(month, "%Y-%m")
    following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    previous = (first - timedelta(days=1)).replace(day=1)
    shift = timedelta(minutes=tz_minutes)

    def utc(local: datetime) -> str:
        return (local - shift).strftime("%Y-%m-%dT%H:%M:%SZ")

    return utc(first), utc(following), utc(previous)


def current_month(tz_minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=tz_minutes)).strftime("%Y-%m")


def for_client(client_id: Optional[str], month: str, tz_minutes: int) -> dict:
    start, end, previous_start = _month_bounds(month, tz_minutes)
    # UTC text -> the browser's local time
    local = "((created_at::timestamptz AT TIME ZONE 'UTC') + make_interval(mins => %s))"
    report = {
        "month": month,
        "months": [],
        "documents": 0,
        "pages": 0,
        "previous_pages": 0,
        "languages": [],
        "days": [],
        "results": {"done": 0, "failed": 0},
        "top_failure": None,
    }
    if not client_id:
        return report

    with get_connection() as conn:
        mine, period = "client_id = %s", "created_at >= %s AND created_at < %s"
        row = conn.execute(
            f"""SELECT COUNT(*) FILTER (WHERE status = 'success'), COUNT(*) FILTER (WHERE status = 'failed'),
                       COALESCE(SUM(CASE WHEN status = 'success' THEN pages END), 0)
                FROM translations WHERE {mine} AND {period}""",
            (client_id, start, end),
        ).fetchone()
        report["results"] = {"done": row[0] or 0, "failed": row[1] or 0}
        report["documents"], report["pages"] = row[0] or 0, row[2]

        report["previous_pages"] = conn.execute(
            f"""SELECT COALESCE(SUM(pages), 0) FROM translations
                WHERE {mine} AND status = 'success' AND {period}""",
            (client_id, previous_start, start),
        ).fetchone()[0]

        report["languages"] = [
            {"code": code, "documents": count}
            for code, count in conn.execute(
                f"""SELECT target_language, COUNT(*) AS n FROM translations
                    WHERE {mine} AND status = 'success' AND {period}
                    GROUP BY target_language ORDER BY n DESC, target_language""",
                (client_id, start, end),
            )
        ]

        report["days"] = [
            {"date": day, "pages": pages}
            for day, pages in conn.execute(
                f"""SELECT to_char({local}, 'YYYY-MM-DD') AS day, COALESCE(SUM(pages), 0)
                    FROM translations WHERE {mine} AND status = 'success' AND {period}
                    GROUP BY day ORDER BY day""",
                (tz_minutes, client_id, start, end),
            )
        ]

        failure = conn.execute(
            f"""SELECT error_message, COUNT(*) AS n FROM translations
                WHERE {mine} AND status = 'failed' AND error_message IS NOT NULL AND {period}
                GROUP BY error_message ORDER BY n DESC LIMIT 1""",
            (client_id, start, end),
        ).fetchone()
        report["top_failure"] = failure[0] if failure else None

        report["months"] = [
            m for (m,) in conn.execute(
                f"""SELECT DISTINCT to_char({local}, 'YYYY-MM') AS m FROM translations
                    WHERE {mine} ORDER BY m DESC""",
                (tz_minutes, client_id),
            )
        ]
    return report

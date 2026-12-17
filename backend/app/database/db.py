"""SQLite database: a single file, DATA_DIR/app.db.

Tables
  translations  one row per translation attempt: history + usage & cost
  audit_log     who did what and when (no document content); rows cannot be changed
  settings      prices used to estimate the Azure cost
  feedback      messages sent with "Send feedback" (screenshot saved under FILES_DIR/feedback)
  report_*      ready-made views (usage per day/month/language/file type, audit log, feedback)

Usage, cost and the audit log are NOT exposed through the API or the UI: they are
read only by opening this file, so access is controlled by who can open the folder.
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from app.config.settings import settings

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS translations (
    id               TEXT PRIMARY KEY,
    client_id        TEXT,                -- anonymous browser id (becomes user_id with logins)
    created_at       TEXT NOT NULL,       -- UTC, ISO 8601
    status           TEXT NOT NULL CHECK (status IN ('success', 'failed')),
    original_name    TEXT NOT NULL,
    original_type    TEXT,                -- extension, e.g. .pdf
    original_size    INTEGER,             -- bytes
    output_name      TEXT,
    output_type      TEXT,
    output_mime      TEXT,
    output_size      INTEGER,
    source_language  TEXT,                -- NULL = detected automatically
    target_language  TEXT NOT NULL,
    pages            INTEGER,
    scanned_pages    INTEGER,             -- PDF pages read with OCR (NULL = not recorded)
    characters       INTEGER NOT NULL DEFAULT 0,
    images           INTEGER NOT NULL DEFAULT 0,
    cost_inr         REAL NOT NULL DEFAULT 0,
    duration_ms      INTEGER,
    error_message    TEXT,
    original_path    TEXT,                -- relative to FILES_DIR
    output_path      TEXT,
    files_deleted_at TEXT,                -- set when the saved files are removed
    hidden_at        TEXT                 -- set when removed from history (usage is kept)
);
CREATE INDEX IF NOT EXISTS idx_translations_client  ON translations (client_id, created_at);
CREATE INDEX IF NOT EXISTS idx_translations_created ON translations (created_at);

CREATE TABLE IF NOT EXISTS audit_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at     TEXT NOT NULL,
    action         TEXT NOT NULL,
    client_id      TEXT,
    ip_address     TEXT,
    user_agent     TEXT,
    translation_id TEXT,
    details        TEXT                   -- JSON
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log (created_at);
CREATE INDEX IF NOT EXISTS idx_audit_action  ON audit_log (action);

CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is read-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is read-only'); END;

CREATE TABLE IF NOT EXISTS feedback (
    id              TEXT PRIMARY KEY,
    created_at      TEXT NOT NULL,       -- UTC, ISO 8601
    client_id       TEXT,                -- anonymous browser id (becomes user_id with logins)
    message         TEXT NOT NULL,
    page            TEXT,                -- screen the user was on: translate, history, help
    screenshot_path TEXT,                -- relative to FILES_DIR, NULL if none
    ip_address      TEXT,
    user_agent      TEXT
);
CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback (created_at);

CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    description TEXT,
    updated_at  TEXT NOT NULL
);
"""

# Ready-made reports for the people allowed to open the database (not shown in the UI).
# Times are converted to India time (IST, UTC+5:30). Recreated on every start so
# changes here take effect.
_IST = "'+5 hours', '+30 minutes'"
REPORT_VIEWS = f"""
DROP VIEW IF EXISTS report_translations;
CREATE VIEW report_translations AS
SELECT datetime(created_at, {_IST})            AS time_ist,
       status, original_name, original_type AS file_type, output_type,
       ROUND(original_size / 1024.0, 1)        AS size_kb,
       COALESCE(source_language, 'auto')       AS source_language,
       target_language, pages, characters, images,
       ROUND(cost_inr, 2)                      AS cost_inr,
       ROUND(duration_ms / 1000.0, 1)          AS seconds,
       error_message, client_id,
       CASE WHEN hidden_at IS NOT NULL THEN 'deleted by user'
            WHEN files_deleted_at IS NOT NULL THEN 'files expired'
            ELSE 'in history' END              AS history_state,
       id
FROM translations ORDER BY created_at DESC;

DROP VIEW IF EXISTS report_usage_daily;
CREATE VIEW report_usage_daily AS
SELECT date(created_at, {_IST})                AS day_ist,
       SUM(status = 'success')                 AS translations,
       SUM(status = 'failed')                  AS failed,
       SUM(CASE WHEN status = 'success' THEN pages ELSE 0 END)      AS pages,
       SUM(CASE WHEN status = 'success' THEN characters ELSE 0 END) AS characters,
       SUM(CASE WHEN status = 'success' THEN images ELSE 0 END)     AS images,
       ROUND(SUM(cost_inr), 2)                 AS cost_inr_excl_gst,
       ROUND(SUM(cost_inr) * 1.18, 2)          AS cost_inr_incl_18pct_gst
FROM translations GROUP BY day_ist ORDER BY day_ist DESC;

DROP VIEW IF EXISTS report_usage_monthly;
CREATE VIEW report_usage_monthly AS
SELECT strftime('%Y-%m', created_at, {_IST})   AS month_ist,
       SUM(status = 'success')                 AS translations,
       SUM(status = 'failed')                  AS failed,
       SUM(CASE WHEN status = 'success' THEN pages ELSE 0 END)      AS pages,
       SUM(CASE WHEN status = 'success' THEN characters ELSE 0 END) AS characters,
       SUM(CASE WHEN status = 'success' THEN images ELSE 0 END)     AS images,
       ROUND(SUM(cost_inr), 2)                 AS cost_inr_excl_gst,
       ROUND(SUM(cost_inr) * 1.18, 2)          AS cost_inr_incl_18pct_gst
FROM translations GROUP BY month_ist ORDER BY month_ist DESC;

DROP VIEW IF EXISTS report_usage_by_language;
CREATE VIEW report_usage_by_language AS
SELECT strftime('%Y-%m', created_at, {_IST})   AS month_ist,
       target_language,
       COUNT(*)                                AS translations,
       SUM(pages)                              AS pages,
       ROUND(SUM(cost_inr), 2)                 AS cost_inr_excl_gst
FROM translations WHERE status = 'success'
GROUP BY month_ist, target_language ORDER BY month_ist DESC, translations DESC;

DROP VIEW IF EXISTS report_usage_by_file_type;
CREATE VIEW report_usage_by_file_type AS
SELECT strftime('%Y-%m', created_at, {_IST})   AS month_ist,
       original_type                           AS file_type,
       COUNT(*)                                AS translations,
       SUM(pages)                              AS pages,
       SUM(characters)                         AS characters,
       ROUND(SUM(cost_inr), 2)                 AS cost_inr_excl_gst
FROM translations WHERE status = 'success'
GROUP BY month_ist, original_type ORDER BY month_ist DESC, translations DESC;

DROP VIEW IF EXISTS report_audit_log;
CREATE VIEW report_audit_log AS
SELECT datetime(created_at, {_IST})            AS time_ist,
       action, client_id, ip_address, translation_id, details, user_agent, id
FROM audit_log ORDER BY id DESC;

DROP VIEW IF EXISTS report_feedback;
CREATE VIEW report_feedback AS
SELECT datetime(created_at, {_IST})            AS time_ist,
       message, page,
       CASE WHEN screenshot_path IS NULL THEN 'no' ELSE 'yes' END AS has_screenshot,
       screenshot_path, client_id, ip_address, id
FROM feedback ORDER BY created_at DESC;
"""

# Azure retail prices, Central India, INR, excluding GST (Azure Retail Prices API, Nov 2026)
DEFAULT_PRICES = {
    "price_document_per_million_chars": ("1428.43", "Document Translation, ₹ per 1M characters"),
    "price_text_per_million_chars": ("952.29", "Text Translation (text in images), ₹ per 1M characters"),
    "price_ocr_per_thousand_images": ("142.84", "Document Intelligence Read (OCR), ₹ per 1,000 pages or images"),
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """A connection that commits on success and rolls back on error."""
    conn = sqlite3.connect(settings.DATABASE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Create the data folders, tables and default prices (safe to run every start)."""
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    settings.FILES_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection() as conn:
        conn.execute("PRAGMA journal_mode = WAL")  # readers don't block the writer
        conn.executescript(SCHEMA)
        _add_missing_columns(conn)
        conn.executescript(REPORT_VIEWS)
        now = utc_now()
        conn.executemany(
            """INSERT INTO settings (key, value, description, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET description = excluded.description""",  # keep edited prices
            [(key, value, description, now) for key, (value, description) in DEFAULT_PRICES.items()],
        )
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


# Columns added after the first release: (table, column, definition)
_ADDED_COLUMNS = [
    ("translations", "scanned_pages", "INTEGER"),
]


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """Bring a database made by an older version up to date."""
    for table, column, definition in _ADDED_COLUMNS:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

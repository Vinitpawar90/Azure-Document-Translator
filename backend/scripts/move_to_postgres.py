"""One-time move of the old SQLite database (DATA_DIR/app.db) into PostgreSQL.

Run from the backend folder, with the backend stopped:
    python scripts/move_to_postgres.py

1. Creates the PostgreSQL database named in DATABASE_URL if it does not exist yet.
2. Creates the tables, then copies every row from app.db (rows already there are skipped,
   so running it twice is safe).
3. Checks that PostgreSQL holds at least as many rows as app.db for every table.
4. Only then renames app.db to app.db.before-postgres, so the app can no longer use it.
   Delete that file yourself once you are happy with the move.
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402

from app.config.settings import settings  # noqa: E402
from app.database import db  # noqa: E402

SQLITE_FILE = settings.DATA_DIR / "app.db"
TABLES = {  # table -> its key column
    "translations": "id",
    "feedback": "id",
    "settings": "key",
    "audit_log": "id",
}


def create_database_if_missing() -> None:
    info = psycopg.conninfo.conninfo_to_dict(settings.DATABASE_URL)
    name = info.get("dbname")
    if not name:
        sys.exit("DATABASE_URL has no database name at the end (…:5432/azure_translator).")
    server = psycopg.conninfo.make_conninfo(settings.DATABASE_URL, dbname="postgres")
    with psycopg.connect(server, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            print(f"Created database {name}")


def copy_rows(source: sqlite3.Connection) -> None:
    with db.get_connection() as conn:
        for table, key in TABLES.items():
            if not source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                continue
            rows = source.execute(f"SELECT * FROM {table}").fetchall()
            if not rows:
                print(f"{table}: empty")
                continue
            columns = rows[0].keys()
            statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) DO NOTHING").format(
                sql.Identifier(table),
                sql.SQL(", ").join(map(sql.Identifier, columns)),
                sql.SQL(", ").join(sql.Placeholder() * len(columns)),
                sql.Identifier(key),
            )
            with conn.cursor() as cursor:
                cursor.executemany(statement, [tuple(row) for row in rows])
            print(f"{table}: {len(rows)} rows copied")
        # new audit entries continue after the copied ids
        conn.execute("SELECT setval(pg_get_serial_sequence('audit_log', 'id'),"
                     " COALESCE((SELECT MAX(id) FROM audit_log), 0) + 1, false)")


def counts_match(source: sqlite3.Connection) -> bool:
    ok = True
    with db.get_connection() as conn:
        for table in TABLES:
            try:
                before = source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.OperationalError:
                before = 0
            after = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"  {table:<13} app.db {before:>5}   PostgreSQL {after:>5}")
            ok &= after >= before
    return ok


def main() -> None:
    if not settings.DATABASE_URL or "your-" in settings.DATABASE_URL:
        sys.exit("Set DATABASE_URL in backend/.env first.")
    create_database_if_missing()
    db.init_db()
    print(f"Tables ready in {db.describe()}")

    if not SQLITE_FILE.exists():
        print(f"No {SQLITE_FILE}: nothing to copy.")
        return

    source = sqlite3.connect(SQLITE_FILE)
    source.row_factory = sqlite3.Row
    try:
        copy_rows(source)
        print("Checking:")
        ok = counts_match(source)
    finally:
        source.close()
    db.close_pool()

    if not ok:
        sys.exit("Some rows are missing in PostgreSQL: app.db was left in place.")
    backup = SQLITE_FILE.with_name("app.db.before-postgres")
    SQLITE_FILE.rename(backup)
    for extra in ("app.db-wal", "app.db-shm"):
        leftover = SQLITE_FILE.with_name(extra)
        if leftover.exists():
            leftover.unlink()
    print(f"Done. The old SQLite file is now {backup}; delete it once you are happy.")


if __name__ == "__main__":
    main()

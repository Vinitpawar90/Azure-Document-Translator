"""Manage the words translations must leave as they are, without a restart or redeploy.

Changes take effect on every running server within a minute (they read the terms table).
Run from the backend folder, with DATABASE_URL in backend/.env pointing at the database:

    python scripts/terms.py list
    python scripts/terms.py add-name "Bajaj Allianz"            a name kept inside translated text
    python scripts/terms.py add-line "LIFE GOALS. DONE."        a whole line (logo, tagline) kept untouched
    python scripts/terms.py remove "Bajaj Allianz"
    python scripts/terms.py untranslated [--days 30]            what translations kept in English most

The last one is where names to add come from: phrases users' translations kept in the
original language, across all files, most widespread first. A phrase that should stay as it
is (a product name): add-name. One that should have been translated: a fault worth a look.
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database.db import get_connection, init_db, utc_now  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="every term in the database")
    for name, help_text in (("add-name", "a name kept inside translated text"),
                            ("add-line", "a whole line kept untouched")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("term")
        command.add_argument("--note", default=None, help="why it is kept (optional)")
    remove = commands.add_parser("remove", help="remove a term (both kinds)")
    remove.add_argument("term")
    untranslated = commands.add_parser("untranslated", help="phrases translations kept in the original language")
    untranslated.add_argument("--days", type=int, default=30)
    untranslated.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()

    init_db()  # creates the terms table on a database the app has not started on yet
    with get_connection() as conn:
        if args.command == "list":
            rows = conn.execute("SELECT kind, term, COALESCE(note, '') FROM terms ORDER BY kind, term").fetchall()
            if not rows:
                print("No terms in the database (glossary.txt and keep_as_is.txt still apply).")
            for kind, term, note in rows:
                print(f"{kind:5}  {term}" + (f"   ({note})" if note else ""))
        elif args.command in ("add-name", "add-line"):
            kind = "name" if args.command == "add-name" else "line"
            term = args.term.strip()
            if not term:
                print("The term is empty.")
                return 2
            conn.execute(
                """INSERT INTO terms (term, kind, note, created_at) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (term, kind) DO UPDATE SET note = COALESCE(excluded.note, terms.note)""",
                (term, kind, args.note, utc_now()),
            )
            print(f"Added {kind} {term!r}. Running servers use it within a minute.")
        elif args.command == "remove":
            count = conn.execute("DELETE FROM terms WHERE term = %s", (args.term.strip(),)).rowcount
            print(f"Removed {count} entr{'y' if count == 1 else 'ies'}." if count else
                  "Not in the database (it may be in glossary.txt or keep_as_is.txt).")
        else:
            since = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
            rows = conn.execute(
                """SELECT phrase, COUNT(DISTINCT translation_id) AS documents, SUM(occurrences) AS times,
                          string_agg(DISTINCT target_language, ', ')
                   FROM untranslated_phrases WHERE created_at >= %s
                   GROUP BY phrase ORDER BY documents DESC, times DESC LIMIT %s""",
                (since, args.limit),
            ).fetchall()
            if not rows:
                print(f"Nothing was left untranslated in the last {args.days} days.")
            for phrase, documents, times, languages in rows:
                print(f"{documents:4} files {times:5}x  [{languages}]  {phrase}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Words to leave untranslated, changeable while the app runs: no restart, no redeploy.

Two kinds, each from two places:
- names ("name"): brand and product names kept as they are inside translated text
  (glossary.py). From backend/glossary.txt and the database table `terms`.
- lines ("line"): whole lines left exactly as they are, logos and taglines (keep_as_is.py).
  From backend/keep_as_is.txt and the database table `terms`.

Both are read again at most every REFRESH_SECONDS, so a change takes effect within a
minute on every server. Add or remove entries with scripts/terms.py, or in the database:
    INSERT INTO terms (term, kind, created_at) VALUES ('Bajaj Allianz', 'name', now()::text);
The report_untranslated view lists what users' translations kept in English most often:
the place to look for names to add.

The database part is used only once the app has started it (enable()); tests and scripts
that never connect use the text files alone.
"""
import logging
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("uvicorn.error")

REFRESH_SECONDS = 60
KINDS = ("name", "line")

_lock = threading.Lock()
_enabled = False
_db_terms: Dict[str, Tuple[str, ...]] = {kind: () for kind in KINDS}
_db_loaded_at = 0.0
_files: Dict[Path, Tuple[float, float, Tuple[str, ...]]] = {}  # path -> (checked at, mtime, lines)


def enable() -> None:
    """Read the database table from now on (called at start-up, after the table exists)."""
    global _enabled, _db_loaded_at
    _enabled, _db_loaded_at = True, 0.0


def file_lines(path: Path) -> Tuple[str, ...]:
    """The entries of a text file (one per line, # for comments), read again when it changes."""
    now = time.monotonic()
    with _lock:
        cached = _files.get(path)
        if cached and now - cached[0] < REFRESH_SECONDS:
            return cached[2]
    try:
        mtime = path.stat().st_mtime
        if cached and cached[1] == mtime:
            lines = cached[2]
        else:
            lines = tuple(line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                          if line.strip() and not line.strip().startswith("#"))
    except OSError:
        mtime, lines = 0.0, ()
    with _lock:
        _files[path] = (now, mtime, lines)
    return lines


def database_terms(kind: str) -> Tuple[str, ...]:
    """The entries of one kind in the database table (empty before enable())."""
    global _db_loaded_at
    if not _enabled:
        return ()
    now = time.monotonic()
    with _lock:
        fresh = now - _db_loaded_at < REFRESH_SECONDS
    if not fresh:
        loaded = _load()
        with _lock:
            _db_loaded_at = now  # also after a failure: do not ask a sick database on every call
            if loaded is not None:
                _db_terms.update(loaded)
    with _lock:
        return _db_terms.get(kind, ())


def _load() -> Optional[Dict[str, Tuple[str, ...]]]:
    from app.database.db import get_connection  # here: the services work without a database
    try:
        with get_connection() as conn:
            rows = conn.execute("SELECT term, kind FROM terms").fetchall()
    except Exception:
        logger.warning("Could not read the terms table; using the last terms read", exc_info=True)
        return None
    found: Dict[str, List[str]] = {kind: [] for kind in KINDS}
    for term, kind in rows:
        if kind in found and term and term.strip():
            found[kind].append(term.strip())
    return {kind: tuple(terms) for kind, terms in found.items()}


def refresh_now() -> None:
    """Forget what was read, so the next use reads the files and the table again."""
    global _db_loaded_at
    with _lock:
        _db_loaded_at = 0.0
        _files.clear()

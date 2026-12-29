"""Text to leave exactly as it is (logos, taglines), read from backend/keep_as_is.txt.

A line of text that reads like an entry is not translated, not removed and not redrawn:
in a PDF its original lettering stays on the page; in a picture or scanned page it is
not covered. (glossary.txt is different: its names are not translated, but the text
around them is, and the line is redrawn in the app's font.)

Matching: the whole line must equal an entry, ignoring spaces and punctuation; upper and
lower case count, so a logo's "LIFE" is kept and an ordinary heading "Life" is not.

Entries come from keep_as_is.txt (one per line, # for comments) and the database table
`terms` (kind 'line'); changes to either take effect within a minute, without a restart.
"""
import re
from functools import lru_cache
from typing import FrozenSet, Tuple

from app.config.settings import BACKEND_DIR
from app.services.text import term_store

KEEP_FILE = BACKEND_DIR / "keep_as_is.txt"

_NOT_LETTER = re.compile(r"[\W_]+")  # spaces and punctuation, in any script


def _key(text: str) -> str:
    return _NOT_LETTER.sub("", text)


def entries() -> FrozenSet[str]:
    return _keys(term_store.file_lines(KEEP_FILE) + term_store.database_terms("line"))


@lru_cache(maxsize=8)
def _keys(lines: Tuple[str, ...]) -> FrozenSet[str]:
    keys = {_key(line) for line in lines}
    keys.discard("")
    return frozenset(keys)


def keep(text: str) -> bool:
    """The line reads exactly like an entry of keep_as_is.txt: leave it as it is."""
    found = entries()
    return bool(found) and _key(text) in found

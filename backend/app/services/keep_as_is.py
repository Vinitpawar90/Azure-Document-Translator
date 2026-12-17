"""Text to leave exactly as it is (logos, taglines), read from backend/keep_as_is.txt.

A line of text that reads like an entry is not translated, not removed and not redrawn:
in a PDF its original lettering stays on the page; in a picture or scanned page it is
not covered. (glossary.txt is different: its names are not translated, but the text
around them is, and the line is redrawn in the app's font.)

Matching: the whole line must equal an entry, ignoring spaces and punctuation; upper and
lower case count, so a logo's "LIFE" is kept and an ordinary heading "Life" is not.

Edit keep_as_is.txt (one entry per line, # for comments) and restart the backend.
"""
import re
from functools import lru_cache
from typing import FrozenSet

from app.config.settings import BACKEND_DIR

KEEP_FILE = BACKEND_DIR / "keep_as_is.txt"

_NOT_LETTER = re.compile(r"[\W_]+")  # spaces and punctuation, in any script


def _key(text: str) -> str:
    return _NOT_LETTER.sub("", text)


@lru_cache(maxsize=1)
def entries() -> FrozenSet[str]:
    try:
        lines = KEEP_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return frozenset()
    keys = {_key(line) for line in lines if line.strip() and not line.strip().startswith("#")}
    keys.discard("")
    return frozenset(keys)


def keep(text: str) -> bool:
    """The line reads exactly like an entry of keep_as_is.txt: leave it as it is."""
    found = entries()
    return bool(found) and _key(text) in found

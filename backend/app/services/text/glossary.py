"""Terms that must never be translated (brand and product names), read from backend/glossary.txt.

Without this, Translator turns names into ordinary words ("Bajaj Life" became "बाज लाइफ").

- Text Translation (PDF text, pictures, scanned pages): each term is wrapped in
  <span class="notranslate"> and the text is sent as HTML, so Azure copies it unchanged.
- Document Translation (Word, PowerPoint, Excel, ...): the terms are sent as a glossary
  file that maps each term to itself.

Names come from glossary.txt (one per line, # for comments) and the database table `terms`
(kind 'name'); changes to either take effect within a minute, without a restart (term_store).
"""
import html
import re
import unicodedata
from functools import lru_cache
from typing import List, Optional, Tuple

from app.config.settings import BACKEND_DIR
from app.services.text import term_store

GLOSSARY_FILE = BACKEND_DIR / "glossary.txt"

# stand for the opening and closing tags while a translation is put back into plain text
_OPEN, _CLOSE = "\ue000", "\ue001"
_SPAN = re.compile(r"</?span\b[^>]*>", re.I)


def terms() -> List[str]:
    found = set(term_store.file_lines(GLOSSARY_FILE)) | set(term_store.database_terms("name"))
    return sorted(found, key=len, reverse=True)  # longest first: "Bajaj Life" before "Bajaj"


def _pattern():
    return _whole_words(tuple(terms()))


@lru_cache(maxsize=8)
def _whole_words(found: Tuple[str, ...]) -> Optional["re.Pattern[str]"]:
    if not found:
        return None
    alternatives = "|".join(re.escape(term) for term in found)
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.I)


def has_terms(text: str) -> bool:
    pattern = _pattern()
    return bool(pattern and pattern.search(text))


def protect(text: str) -> str:
    """The text as HTML, with every term marked so Translator leaves it alone."""
    pattern = _pattern()
    if pattern is None:
        return html.escape(text, quote=False)
    out, last = [], 0
    for match in pattern.finditer(text):
        out.append(html.escape(text[last:match.start()], quote=False))
        out.append(f'<span class="notranslate">{html.escape(match.group(), quote=False)}</span>')
        last = match.end()
    out.append(html.escape(text[last:], quote=False))
    return "".join(out)


def restore(translated_html: str) -> str:
    """Plain text from a translation of protect()'s output. Azure sometimes drops the space
    next to a protected term ("Platinumसादर"); a term is always a whole word, so put it back.

    Only at the marked terms: the same letters inside other words ("AI" in "said") are not terms."""
    marked = _SPAN.sub(lambda m: _CLOSE if m.group().startswith("</") else _OPEN, translated_html)
    out: List[str] = []
    for piece in re.split(f"([{_OPEN}{_CLOSE}])", html.unescape(marked)):
        if piece == _OPEN:
            if out and _in_word(out[-1][-1]):
                out.append(" ")
        elif piece == _CLOSE:
            out.append(_CLOSE)
        elif piece:
            if out and out[-1] == _CLOSE:
                out.pop()
                if out and _in_word(piece[0]) and _in_word(out[-1][-1]):
                    out.append(" ")
            out.append(piece)
    return "".join(piece for piece in out if piece != _CLOSE)


def _in_word(ch: str) -> bool:
    """A letter, digit or vowel sign (the signs of Indian scripts are marks, not letters)."""
    return ch.isalnum() or unicodedata.category(ch).startswith("M")


def tsv() -> bytes:
    """Glossary file for Document Translation: each term (as written, upper case and
    title case, since matching there is case-sensitive) mapped to itself."""
    variants = []
    for term in terms():
        for form in (term, term.upper(), term.title()):
            if form not in variants:
                variants.append(form)
    return "".join(f"{form}\t{form}\n" for form in variants).encode("utf-8")

"""Terms that must never be translated (brand and product names), read from backend/glossary.txt.

Without this, Translator turns names into ordinary words ("Bajaj Life" became "बाज लाइफ").

- Text Translation (PDF text, pictures, scanned pages): each term is wrapped in
  <span class="notranslate"> and the text is sent as HTML, so Azure copies it unchanged.
- Document Translation (Word, PowerPoint, Excel, ...): the terms are sent as a glossary
  file that maps each term to itself.

Edit glossary.txt (one term per line, # for comments) and restart the backend.
"""
import html
import re
from functools import lru_cache
from typing import List

from app.config.settings import BACKEND_DIR

GLOSSARY_FILE = BACKEND_DIR / "glossary.txt"

_SPAN = re.compile(r"</?span\b[^>]*>", re.I)


@lru_cache(maxsize=1)
def terms() -> List[str]:
    try:
        lines = GLOSSARY_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found = {line.strip() for line in lines if line.strip() and not line.strip().startswith("#")}
    return sorted(found, key=len, reverse=True)  # longest first: "Bajaj Life" before "Bajaj"


@lru_cache(maxsize=1)
def _pattern():
    if not terms():
        return None
    alternatives = "|".join(re.escape(term) for term in terms())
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
    next to a protected term ("Platinumसादर"); a term is always a whole word, so put it back."""
    text = html.unescape(_SPAN.sub("", translated_html))
    pattern = _loose_pattern()
    if pattern is None:
        return text
    text = pattern.sub(lambda m: (" " if m.start() > 0 and text[m.start() - 1].isalnum() else "") + m.group(), text)
    return pattern.sub(lambda m: m.group() + (" " if m.end() < len(text) and text[m.end()].isalnum() else ""), text)


@lru_cache(maxsize=1)
def _loose_pattern():
    """Terms anywhere, even glued to other letters (the case restore() repairs)."""
    if not terms():
        return None
    return re.compile("|".join(re.escape(term) for term in terms()), re.I)


def tsv() -> bytes:
    """Glossary file for Document Translation: each term (as written, upper case and
    title case, since matching there is case-sensitive) mapped to itself."""
    variants = []
    for term in terms():
        for form in (term, term.upper(), term.title()):
            if form not in variants:
                variants.append(form)
    return "".join(f"{form}\t{form}\n" for form in variants).encode("utf-8")

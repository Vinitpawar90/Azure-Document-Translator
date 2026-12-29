"""Checks every finished translation for text left in the original language.

Runs on the file the user downloads, after every translation pass, so it measures what
the user really gets. Its result is:
- saved with the translation (translations.words, .untranslated_words) and, phrase by
  phrase, in untranslated_phrases: the report_untranslated view lists the phrases kept
  most often across all users' files, i.e. the names to add (scripts/terms.py) or the
  faults to look into, before anyone has to report them;
- shown to the user as a notice when a noticeable part was left, with examples.

What it can tell: English left in a translation into another script (Hindi, Marathi, ...),
and text in another script left in a translation into English or a language written like
it. It cannot tell English from French (same letters), and text inside pictures is not
read (that would mean paying for OCR again). It never makes a translation fail.
"""
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pymupdf

from app.services.text import keep_as_is, leftover_english
from app.utils.locks import MUPDF_LOCK

logger = logging.getLogger("uvicorn.error")

# words are split at spaces: regular expressions do not count the vowel signs of Indian
# scripts (ा ि ्) as letters, so they would cut "कृपया" into pieces
_TOKEN = re.compile(r"\S+")


def _word_count(text: str) -> int:
    """Words with at least one letter, in any script."""
    return sum(1 for token in _TOKEN.findall(text) if any(ch.isalpha() for ch in token))


# a notice is shown when at least this many words, and this share of the text, were left
NOTICE_MIN_WORDS = 5
NOTICE_MIN_SHARE = 0.01
MAX_PHRASES = 50          # phrases kept per translation (the most frequent)
MAX_PHRASE_CHARS = 200


@dataclass
class QualityResult:
    checked: bool = False          # False: the file's text could not be read (a picture) or judged
    words: int = 0                 # words in the translated file
    leftover_words: int = 0        # of them, left in the original language
    phrases: Dict[str, int] = field(default_factory=dict)  # phrase left -> times found

    @property
    def share(self) -> float:
        return self.leftover_words / self.words if self.words else 0.0

    def notice(self) -> str:
        if self.leftover_words < NOTICE_MIN_WORDS or self.share < NOTICE_MIN_SHARE:
            return ""
        examples = ", ".join(f"“{phrase}”" for phrase, _ in Counter(self.phrases).most_common(3))
        return (f"{self.leftover_words} words were left in the original language (for example {examples}). "
                "The translation service could not translate them, even when they were sent again on their "
                "own; if any should have been translated, please tell us with Send feedback.")


def _pdf_texts(content: bytes) -> List[str]:
    with MUPDF_LOCK, pymupdf.open(stream=content, filetype="pdf") as doc:
        return [line for page in doc for line in page.get_text("text").splitlines() if line.strip()]


def texts_of(content: bytes, extension: str) -> Optional[List[str]]:
    """The text of a translated file, line by line (None for pictures)."""
    if extension == ".pdf":
        return _pdf_texts(content)
    if extension in leftover_english.OFFICE_PARTS:
        return leftover_english.office_texts(content, extension)
    if extension in leftover_english.TEXT_EXTENSIONS | leftover_english.HTML_EXTENSIONS:
        return leftover_english.text_file_texts(content, extension)
    return None


def check(content: bytes, extension: str, target_language: Optional[str] = None) -> QualityResult:
    """Measure the text left in the original language, by the same rules as the second
    translation pass (leftover_english): what it would still pick up is what is counted."""
    try:
        texts = texts_of(content, extension)
        if texts is None:
            return QualityResult()
        texts = [text for text in texts if text.strip() and not keep_as_is.keep(text)]
        result = QualityResult(checked=True, words=sum(_word_count(text) for text in texts))
        if not result.words:
            return result

        other_script = leftover_english.target_writes_other_script(target_language, texts)
        phrases: Counter = Counter()
        for text in texts:
            for start, end in leftover_english._pieces(text, other_script):
                phrases[text[start:end].strip()] += 1
        result.leftover_words = sum(_word_count(phrase) * times for phrase, times in phrases.items())
        result.phrases = {phrase[:MAX_PHRASE_CHARS]: times for phrase, times in phrases.most_common(MAX_PHRASES)}
        return result
    except Exception:
        logger.exception("Checking the translation for untranslated text failed")
        return QualityResult()

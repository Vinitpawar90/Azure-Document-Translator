"""Translates text Azure left in the original language: a second pass after every translation.

Azure keeps some text as it is: titles in quotes ("Chatbot Implementation in Customer
Service ..."), names of conferences, words in capitals it takes for short forms (HI, OK,
CUSTOMER SERVICE), single words it cannot place. Sent again on their own, such pieces are
translated. So after each translation:

1. the text still in the original language is found: into Hindi, Marathi and other scripts,
   English left behind (quoted titles as a whole, other runs of words, split at commas so a
   list is done item by item); into English and other languages written in Latin letters,
   text left in another script (Hindi left in an English translation);
2. these pieces are sent to Azure again, alone, from the document's language when it is
   known (one request for all of them);
3. a piece that still comes back unchanged is tried once more in small letters
   ("HI" -> "hi" -> "नमस्कार"), since Azure leaves words in capitals alone;
4. each piece is swapped for its translation once that is no longer in the original script.

Never touched: names in glossary.txt and lines in keep_as_is.txt (the user's own lists),
e-mail and web addresses, codes mixing letters and digits (AB12345, Seq2Seq, GPT-4),
single letters and Roman numerals (Plan A, Part II), and English Azure added in brackets
after a translated term ("डीप लर्निंग (deep learning)"). Any failure leaves the first
translation as it was: this pass never breaks a translation.
"""
import html
import io
import logging
import re
import zipfile
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from app.services.text import glossary, keep_as_is
from app.utils import xml_text

logger = logging.getLogger("uvicorn.error")

Translate = Callable[[List[str]], List[str]]

_WORD = r"[A-Za-z][A-Za-z0-9]*(?:['’\-][A-Za-z0-9]+)*"
# words in Latin letters in a row: joined by spaces, "&", "/" or ":" (not commas: a list is split)
_RUN = re.compile(rf"{_WORD}(?:(?:[ \t]+|[ \t]*[&/:][ \t]*){_WORD})*")
# a quoted title, mainly in Latin letters, translated as a whole (commas and all)
_QUOTED = re.compile(r"[\"“”'‘’]([A-Za-z][^\"“”\n]{3,300}?)[\"“”'‘’](?![A-Za-z])")
# never touched: e-mail and web addresses, file names
_ADDRESS = re.compile(r"\S+@\S+|(?:https?://|www\.)\S+|\b\S+\.(?:com|org|net|in|edu|gov|pdf|docx?|pptx?)\b", re.I)
# a word: letters only (any case), not a code mixed with digits (AB12345, Seq2Seq)
_LETTERS_WORD = re.compile(r"^[A-Za-z]+(?:['’\-][A-Za-z]+)*$")
# Roman numerals (Part II, Schedule IV): numbers, not words
_ROMAN = re.compile(r"^(?=[MDCLXVI])M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
_TOKEN = re.compile(r"\S+")
_PUNCTUATION = "\"'“”‘’.,;:!?()[]{}<>«»|/\\-–—…*•·"

# Languages written in Latin letters (Azure codes, before any "-"). Into these, what is left
# behind is text in another script; into any other language, it is text in Latin letters.
LATIN_SCRIPT_LANGUAGES = {
    "af", "ast", "az", "bs", "ca", "cs", "cy", "da", "de", "en", "eo", "es", "et", "eu", "fi", "fil",
    "fj", "fo", "fr", "fy", "ga", "gd", "gl", "ha", "haw", "hr", "ht", "hu", "id", "ig", "is", "it",
    "jv", "ku", "kmr", "la", "lb", "lg", "ln", "lt", "lus", "lv", "mg", "mi", "ms", "mt", "mww", "nb", "nl",
    "nn", "no", "ny", "otq", "pl", "pt", "ro", "ru-latn", "rw", "sk", "sl", "sm", "sn", "so", "sq",
    "sr-latn", "st", "su", "sv", "sw", "tk", "tl", "tn", "to", "tr", "ty", "uz", "vi", "wo", "xh",
    "yo", "yua", "zu",
}

# when the target is not known: share of letters in another script above which the
# translation is taken to be into another script
MIN_OTHER_SCRIPT = 0.15


def _latin(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha() and ord(ch) < 0x250)


def _non_latin(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha() and ord(ch) >= 0x370)


def _other_script(texts: Sequence[str]) -> float:
    letters = sum(1 for text in texts for ch in text if ch.isalpha())
    other = sum(_non_latin(text) for text in texts)
    return other / letters if letters else 0.0


def target_writes_other_script(target_language: Optional[str], texts: Sequence[str] = ()) -> bool:
    """True when the translation is into a language not written in Latin letters (Hindi, ...).

    From the target language when known; otherwise from the translation itself."""
    if target_language:
        code = target_language.lower()
        return code not in LATIN_SCRIPT_LANGUAGES and code.split("-")[0] not in LATIN_SCRIPT_LANGUAGES
    return _other_script(texts) >= MIN_OTHER_SCRIPT


def _is_word(token: str) -> bool:
    """A word worth translating: letters only, more than one, not a Roman numeral."""
    return bool(_LETTERS_WORD.match(token)) and len(token) >= 2 and not _ROMAN.match(token)


def _worth_translating(piece: str) -> bool:
    if keep_as_is.keep(piece):
        return False
    if glossary.has_terms(piece):
        # a name from the glossary on its own stays; with other words it is sent protected
        piece = re.sub(r'<span class="notranslate">.*?</span>', " ", glossary.protect(piece))
    return any(_is_word(word) for word in re.findall(_WORD, piece))


def _masked(text: str) -> str:
    """The text with e-mail and web addresses blanked out, at the same length."""
    masked = list(text)
    for match in _ADDRESS.finditer(text):
        for i in range(match.start(), match.end()):
            masked[i] = "\0"
    return "".join(masked)


def _latin_pieces(text: str) -> List[Tuple[int, int]]:
    """(start, end) of each piece in Latin letters (English) worth translating again."""
    masked_text = _masked(text)
    found: List[Tuple[int, int]] = []
    for match in _QUOTED.finditer(masked_text):
        inner = match.group(1)
        letters = sum(1 for ch in inner if ch.isalpha())
        if letters and _latin(inner) / letters > 0.8 and _worth_translating(inner):
            found.append((match.start(1), match.end(1)))

    def taken(start, end):
        return any(s < end and start < e for s, e in found)

    for match in _RUN.finditer(masked_text):
        start, end = match.span()
        if taken(start, end) or not _worth_translating(match.group()):
            continue
        before, after = masked_text[:start].rstrip(), masked_text[end:].lstrip()
        if before.endswith("(") and after.startswith(")") and _other_script([before[-40:]]) > 0.5:
            continue  # English Azure added in brackets after the translated term
        found.append((start, end))
    return sorted(found)


def _other_script_pieces(text: str) -> List[Tuple[int, int]]:
    """(start, end) of each run of words in another script (Hindi left in an English translation).

    Words are split at spaces: regular expressions do not count the vowel signs of Indian
    scripts (ा ि ्) as letters."""
    found, run = [], []
    for match in _TOKEN.finditer(text):
        letters = [ch for ch in match.group() if ch.isalpha()]
        if letters and all(ord(ch) >= 0x370 for ch in letters):
            run.append(match)
            continue
        if run:
            found.append(run)
        run = []
    if run:
        found.append(run)
    spans = []
    for words in found:
        start, end = words[0].start(), words[-1].end()
        while start < end and text[start] in _PUNCTUATION:
            start += 1
        while end > start and text[end - 1] in _PUNCTUATION:
            end -= 1
        piece = text[start:end]
        if not piece or keep_as_is.keep(piece):
            continue
        if glossary.has_terms(piece):  # a name from the glossary on its own stays
            rest = re.sub(r'<span class="notranslate">.*?</span>', " ", glossary.protect(piece))
            if not _non_latin(rest):
                continue
        spans.append((start, end))
    return spans


def _pieces(text: str, other_script: bool = True) -> List[Tuple[int, int]]:
    """(start, end) of each piece left in the original language.

    other_script: the translation is into another script (Hindi, ...), so what is left is in
    Latin letters; otherwise it is into Latin letters, and what is left is in another script."""
    return _latin_pieces(text) if other_script else _other_script_pieces(text)


def _translated(piece: str, result: str, other_script: bool) -> bool:
    """The result is no longer in the piece's script (at most half of it is left)."""
    if not result.strip():
        return False
    if other_script:
        return _latin(result) <= _latin(piece) * 0.5
    return _non_latin(result) <= _non_latin(piece) * 0.5


def _translations_of(pieces: List[str], translate: Translate, other_script: bool = True) -> Dict[str, str]:
    """{piece: its translation}, only for pieces that really came out translated.

    Pieces still unchanged are tried once more in small letters: Azure leaves words in
    capitals alone (HI, OK, CUSTOMER SERVICE), taking them for short forms."""
    unique = sorted(set(pieces))
    if not unique:
        return {}
    done: Dict[str, str] = {}
    for piece, result in zip(unique, translate(unique)):
        if _translated(piece, result, other_script):
            done[piece] = result.strip()
    again = [piece for piece in unique if piece not in done and piece != piece.lower()]
    if again:
        for piece, result in zip(again, translate([piece.lower() for piece in again])):
            if _translated(piece, result, other_script):
                done[piece] = result.strip()
    return done


def finish_texts(translations: List[str], translate: Translate,
                 target_language: Optional[str] = None) -> List[str]:
    """The translations, with the text Azure left in the original language translated."""
    try:
        other_script = target_writes_other_script(target_language, translations)
        spans = [_pieces(text, other_script) for text in translations]
        wanted = [text[s:e] for text, found in zip(translations, spans) for s, e in found]
        if not wanted:
            return translations
        done = _translations_of(wanted, translate, other_script)
        if not done:
            return translations
        out = []
        for text, found in zip(translations, spans):
            for start, end in reversed(found):
                new = done.get(text[start:end])
                if new:
                    text = text[:start] + new + text[end:]
            out.append(text)
        return out
    except Exception:  # never let this pass break a translation
        logger.exception("Translating leftover text failed; keeping Azure's translation")
        return translations


# ---------- Word, PowerPoint and Excel files (translated by Document Translation) ----------

# text run, or the end of a paragraph, in each kind of XML. (?<!/): an empty run written as
# <w:t xml:space="preserve" /> has no text and no closing tag of its own
_WORD_TEXT = re.compile(r"(<w:t(?:\s[^>]*)?(?<!/)>)(.*?)(</w:t>)|</w:p>", re.S)
_DRAWING_TEXT = re.compile(r"(<a:t(?:\s[^>]*)?(?<!/)>)(.*?)(</a:t>)|</a:p>", re.S)  # slides, shapes, charts, SmartArt
# Excel writes <t>, Azure's translated files <x:t>: the prefix may be anything
_CELL_TEXT = re.compile(r"(<(?:\w+:)?t(?:\s[^>]*)?(?<!/)>)(.*?)(</(?:\w+:)?t>)|</(?:\w+:)?si>|</(?:\w+:)?is>", re.S)
# charts and SmartArt keep their text in drawing markup in every format
_DRAWINGS = r"(?:word|ppt|xl)/(?:charts/chart\d+|diagrams/data\d+|drawings/drawing\d+)\.xml$"

# per format: (text marker, parts of the file it is used in)
OFFICE_PARTS = {
    ".docx": [(_WORD_TEXT, re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")),
              (_DRAWING_TEXT, re.compile(_DRAWINGS))],
    # masters and layouts too: their footers, bands and labels show on every slide
    ".pptx": [(_DRAWING_TEXT, re.compile(r"ppt/(slides/slide|notesSlides/notesSlide|slideLayouts/slideLayout"
                                         r"|slideMasters/slideMaster)\d+\.xml$")),
              (_DRAWING_TEXT, re.compile(_DRAWINGS))],
    ".xlsx": [(_CELL_TEXT, re.compile(r"xl/(sharedStrings|worksheets/sheet\d+)\.xml$")),
              (_DRAWING_TEXT, re.compile(_DRAWINGS))],
}


def _paragraphs(xml: str, token) -> List[List[Tuple[int, int, str]]]:
    """Each paragraph as its text runs: (start, end, text) of the text inside each run."""
    paragraphs, current = [], []
    for match in token.finditer(xml):
        if match.group(1):
            current.append((match.start(2), match.end(2), xml_text.decode(match.group(2))))
        elif current:
            paragraphs.append(current)
            current = []
    if current:
        paragraphs.append(current)
    return paragraphs


def _office_parts(archive: zipfile.ZipFile, extension: str) -> Dict[str, Tuple[str, "re.Pattern[str]"]]:
    """{part name: (its XML, its text marker)} for the parts holding the file's text."""
    found = {}
    for name in archive.namelist():
        for token, parts in OFFICE_PARTS.get(extension, ()):
            if parts.search(name) and name not in found:
                found[name] = (archive.read(name).decode("utf-8"), token)
    return found


def office_texts(content: bytes, extension: str) -> List[str]:
    """The paragraphs of text in a DOCX/PPTX/XLSX (empty if it cannot be read)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        parts = _office_parts(archive, extension)
    except (zipfile.BadZipFile, UnicodeDecodeError, KeyError):
        return []
    return ["".join(run[2] for run in p) for x, token in parts.values() for p in _paragraphs(x, token)]


def finish_office_file(content: bytes, extension: str, translate: Translate,
                       target_language: Optional[str] = None) -> bytes:
    """The translated DOCX/PPTX/XLSX, with the text Azure left in the original language translated.

    Formatting stays: a piece's translation goes into the run where the piece starts, and
    the piece's characters are taken out of the runs it continued into.
    """
    if extension not in OFFICE_PARTS:
        return content
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        parts = _office_parts(archive, extension)
        paragraphs = {name: _paragraphs(x, token) for name, (x, token) in parts.items()}
        texts = ["".join(run[2] for run in p) for ps in paragraphs.values() for p in ps]
        other_script = target_writes_other_script(target_language, texts)
        wanted = [text[s:e] for text in texts for s, e in _pieces(text, other_script)]
        done = _translations_of(wanted, translate, other_script)
        if not done:
            return content

        changed = {}
        for name, (x, _token) in parts.items():
            edits = []  # (start, end, new escaped text) in x
            for paragraph in paragraphs[name]:
                text = "".join(run[2] for run in paragraph)
                found = [(s, e) for s, e in _pieces(text, other_script) if text[s:e] in done]
                if not found:
                    continue
                owners = [i for i, run in enumerate(paragraph) for _ in run[2]]  # run of each character
                chars = [(owner, ch) for owner, ch in zip(owners, text)]
                for start, end in reversed(found):
                    chars[start:end] = [(owners[start], ch) for ch in done[text[start:end]]]
                runs = [""] * len(paragraph)
                for owner, ch in chars:
                    runs[owner] += ch
                edits += [(run[0], run[1], escape(new)) for run, new in zip(paragraph, runs) if new != run[2]]
            if edits:
                out, last = [], 0
                for start, end, new in sorted(edits):
                    out += [x[last:start], new]
                    last = end
                out.append(x[last:])
                edited = "".join(out)
                if xml_text.safe_edit(x, edited):
                    changed[name] = edited
                else:
                    logger.warning("Leftover text in %s kept: replacing it would break the file", name)
        if not changed:
            return content

        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
            for item in archive.infolist():
                data = changed[item.filename].encode("utf-8") if item.filename in changed else archive.read(item.filename)
                target.writestr(item, data)
        return output.getvalue()
    except Exception:  # never let this pass break a translation
        logger.exception("Translating leftover English in %s failed; keeping Azure's translation", extension)
        return content


# ---------- plain text, Markdown, CSV and web pages ----------

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".tsv"}
HTML_EXTENSIONS = {".html", ".htm"}
# in a web page: parts never shown as text (scripts, styles, comments), tags, and the text between
_HTML_PARTS = re.compile(r"(<(script|style)\b.*?</\2\s*>|<!--.*?-->|<[^>]*>)|([^<]+)", re.S | re.I)


def decode_text(content: bytes) -> Tuple[str, str]:
    """(text, encoding) of a text file: UTF-8 (with or without BOM), else Windows-1252."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1"), "latin-1"


def html_text_nodes(page: str) -> List[Tuple[int, int, str]]:
    """(start, end, text) of each piece of shown text in a web page (entities decoded)."""
    return [(m.start(3), m.end(3), html.unescape(m.group(3))) for m in _HTML_PARTS.finditer(page) if m.group(3)]


def text_file_texts(content: bytes, extension: str) -> List[str]:
    """The lines (or shown pieces of a web page) of a text file."""
    text, _ = decode_text(content)
    if extension in HTML_EXTENSIONS:
        return [node for _, _, node in html_text_nodes(text)]
    return text.splitlines()


def _table_cells(text: str, extension: str) -> List[Tuple[int, int, str]]:
    """(start, end, value) of each cell of a CSV or TSV file."""
    first = text.split("\n", 1)[0]
    mark = "\t" if extension == ".tsv" else max(",;\t", key=first.count)
    cell = re.compile(rf'"(?:[^"]|"")*"(?=[{mark}\r\n]|$)|[^{mark}\r\n]+')
    found = []
    for match in cell.finditer(text):
        raw = match.group()
        quoted = len(raw) > 1 and raw[0] == raw[-1] == '"'
        found.append((match.start(), match.end(), raw[1:-1].replace('""', '"') if quoted else raw))
    return found


def _finish_table(text: str, extension: str, translate: Translate, target_language: Optional[str]) -> str:
    """Cell by cell, so a comma or a quote in a translation never starts a new column."""
    cells = _table_cells(text, extension)
    fixed = finish_texts([value for _, _, value in cells], translate, target_language)
    out, last = [], 0
    for (start, end, value), new in zip(cells, fixed):
        if new != value:
            if text[start] == '"' or re.search(r'[",;\t\r\n]', new):
                new = '"' + new.replace('"', '""') + '"'
            out += [text[last:start], new]
            last = end
    return "".join(out) + text[last:]


def finish_text_file(content: bytes, extension: str, translate: Translate,
                     target_language: Optional[str] = None) -> bytes:
    """The translated text file, with the text Azure left in the original language translated."""
    if extension not in TEXT_EXTENSIONS | HTML_EXTENSIONS:
        return content
    try:
        text, _encoding = decode_text(content)
        if extension in HTML_EXTENSIONS:
            nodes = html_text_nodes(text)
            fixed = finish_texts([node for _, _, node in nodes], translate, target_language)
            out, last = [], 0
            for (start, end, node), new in zip(nodes, fixed):
                if new != node:
                    out += [text[last:start], html.escape(new, quote=False)]
                    last = end
            out.append(text[last:])
            result = "".join(out)
        elif extension in (".csv", ".tsv"):
            result = _finish_table(text, extension, translate, target_language)
        else:
            lines = text.split("\n")
            result = "\n".join(finish_texts(lines, translate, target_language))
        if result == text:
            return content
        # UTF-8 always: an older encoding cannot hold the translation's script
        return result.encode("utf-8-sig" if content.startswith(b"\xef\xbb\xbf") else "utf-8")
    except Exception:  # never let this pass break a translation
        logger.exception("Translating leftover English in %s failed; keeping Azure's translation", extension)
        return content

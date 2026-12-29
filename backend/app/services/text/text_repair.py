"""Repairs damaged Devanagari text inside Word / PowerPoint files before translation.

Used for uploaded DOCX/PPTX (PDFs are repaired in pdf_inplace). Two kinds of fix:
- replacements: lines OCR read correctly (pdf_text_fix), swapped in for the broken text;
- rules (devanagari_repair): doubled signs and stray symbols removed.
Files with neither are returned unchanged.
"""
import io
import re
import zipfile
from dataclasses import dataclass
from typing import List, Sequence, Tuple
from xml.sax.saxutils import escape

from app.utils import devanagari_repair as dev, xml_text

# (text element, paragraph end) per format
_FORMATS = {
    ".docx": (re.compile(r"(<w:t(?:\s[^>]*)?(?<!/)>)(.*?)(</w:t>)|</w:p>", re.S),
              re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")),
    ".pptx": (re.compile(r"(<a:t(?:\s[^>]*)?(?<!/)>)(.*?)(</a:t>)|</a:p>", re.S),
              re.compile(r"ppt/(slides/slide|notesSlides/notesSlide)\d+\.xml$")),
}


@dataclass
class RepairResult:
    content: bytes
    repaired: bool = False      # damaged text was found and repaired
    still_damaged: bool = False  # damage remains after the repair
    fixes: int = 0              # damage signs removed
    replaced: int = 0           # lines replaced with their OCR reading


def repair_office_file(content: bytes, extension: str,
                       replacements: Sequence[Tuple[str, str]] = ()) -> RepairResult:
    if extension not in _FORMATS:
        return RepairResult(content)
    token, parts = _FORMATS[extension]
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        names = [name for name in archive.namelist() if parts.search(name)]
        xml = {name: archive.read(name).decode("utf-8") for name in names}
    except (zipfile.BadZipFile, UnicodeDecodeError, KeyError):
        return RepairResult(content)

    before = "".join(_texts(x, token) for x in xml.values())
    damaged = dev.is_damaged(before)
    patterns = _replacement_patterns(replacements)
    if not damaged and not patterns:
        return RepairResult(content)

    counter = [0]
    fixed = {name: _repair_xml(x, token, patterns, damaged, counter) for name, x in xml.items()}
    if not damaged and not counter[0]:
        return RepairResult(content)
    after = "".join(_texts(x, token) for x in fixed.values())

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for item in archive.infolist():
            data = fixed[item.filename].encode("utf-8") if item.filename in fixed else archive.read(item.filename)
            target.writestr(item, data)

    return RepairResult(
        content=output.getvalue(),
        repaired=True,
        still_damaged=dev.is_damaged(after),
        fixes=dev.damage_count(before) - dev.damage_count(after),
        replaced=counter[0],
    )


def _texts(xml: str, token: "re.Pattern[str]") -> str:
    """All text, one line per paragraph (for measuring damage)."""
    out = []
    for match in token.finditer(xml):
        out.append(xml_text.decode(match.group(2)) if match.group(1) else "\n")
    return "".join(out)


def _replacement_patterns(replacements):
    """(regex, new text) per replacement; spaces in the stored text match any spacing."""
    patterns = []
    for old, new in replacements:
        words = old.split()
        if words and new:
            patterns.append((re.compile(r"\s*".join(re.escape(word) for word in words)), new))
    return patterns


def _replace_in_pieces(pieces: List[str], patterns, counter) -> List[str]:
    """Swap matched text for its replacement; the new text goes into the piece where the
    match starts, the matched characters are removed from the other pieces."""
    chars = [(index, ch) for index, piece in enumerate(pieces) for ch in piece]
    for pattern, new in patterns:
        text = "".join(ch for _, ch in chars)
        matches = list(pattern.finditer(text))
        for match in reversed(matches):
            owner = chars[match.start()][0]
            chars[match.start():match.end()] = [(owner, ch) for ch in new]
        counter[0] += len(matches)
    result = [""] * len(pieces)
    for index, ch in chars:
        result[index] += ch
    return result


def _repair_xml(xml: str, token: "re.Pattern[str]", patterns=(), damaged: bool = True,
                counter=None) -> str:
    """Repair each paragraph as a whole, writing the result back into the same runs."""
    counter = counter if counter is not None else [0]
    pieces: List[str] = []
    spans: List[tuple] = []  # (start, end) of each run's text in xml
    replacements: List[tuple] = []

    def flush():
        if pieces:
            fixed = _replace_in_pieces(pieces, patterns, counter) if patterns else list(pieces)
            if damaged:
                fixed = dev.repair_pieces(fixed)
            for (start, end), before, text in zip(spans, pieces, fixed):
                if text != before:
                    replacements.append((start, end, escape(text)))
        pieces.clear()
        spans.clear()

    for match in token.finditer(xml):
        if match.group(1):
            pieces.append(xml_text.decode(match.group(2)))
            spans.append((match.start(2), match.end(2)))
        else:
            flush()
    flush()

    out, last = [], 0
    for start, end, text in replacements:
        out.append(xml[last:start])
        out.append(text)
        last = end
    out.append(xml[last:])
    repaired = "".join(out)
    return repaired if xml_text.safe_edit(xml, repaired) else xml

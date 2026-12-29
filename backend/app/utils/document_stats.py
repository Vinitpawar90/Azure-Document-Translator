"""Counts the characters (what Azure bills for) and pages in a document.

The numbers are estimates of what Azure counts: the visible text, including spaces.
"""
import io
import math
import re
import zipfile
from html.parser import HTMLParser
from typing import Iterable, Optional

import pymupdf

from app.utils.locks import MUPDF_LOCK

# Used when a format has no real pages (txt, csv, ...): one page ≈ 3,000 characters
CHARS_PER_PAGE = 3000

# Text elements inside Office files
_DOCX_TEXT = re.compile(rb"<w:t(?:\s[^>]*)?(?<!/)>(.*?)</w:t>", re.S)
_DRAWING_TEXT = re.compile(rb"<a:t(?:\s[^>]*)?(?<!/)>(.*?)</a:t>", re.S)
_SHEET_TEXT = re.compile(rb"<t(?:\s[^>]*)?(?<!/)>(.*?)</t>", re.S)
_XML_ENTITY = re.compile(r"&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);")

_DOCX_PARTS = re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")
_PPTX_PARTS = re.compile(r"ppt/(slides/slide|notesSlides/notesSlide)\d+\.xml$")
_XLSX_PARTS = re.compile(r"xl/(sharedStrings|worksheets/sheet\d+)\.xml$")


def count_characters(content: bytes, extension: str) -> int:
    """Characters of translatable text in a document (not for images)."""
    try:
        if extension == ".docx":
            return _office_chars(content, _DOCX_PARTS, [_DOCX_TEXT, _DRAWING_TEXT])
        if extension == ".pptx":
            return _office_chars(content, _PPTX_PARTS, [_DRAWING_TEXT])
        if extension == ".xlsx":
            return _office_chars(content, _XLSX_PARTS, [_SHEET_TEXT])
        text = content.decode("utf-8-sig", errors="ignore")
        if extension in (".html", ".htm"):
            return len(_html_text(text))
        return len(text)
    except (zipfile.BadZipFile, ValueError):
        return 0


def count_pages(content: bytes, extension: str, characters: int) -> int:
    """Real page/slide/sheet count where the file has one, otherwise an estimate."""
    pages: Optional[int] = None
    try:
        if extension == ".pdf":
            with MUPDF_LOCK, pymupdf.open(stream=content, filetype="pdf") as pdf:
                pages = pdf.page_count
        elif extension in (".docx", ".pptx"):
            tag = b"Pages" if extension == ".docx" else b"Slides"
            pages = _app_property(content, tag)
        elif extension == ".xlsx":
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                pages = sum(1 for name in archive.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", name))
    except Exception:  # a page count is nice to have, never worth failing over
        pages = None
    return pages if pages else max(1, math.ceil(characters / CHARS_PER_PAGE))


# ---------- helpers ----------

def _office_chars(content: bytes, parts: "re.Pattern[str]", patterns: Iterable["re.Pattern[bytes]"]) -> int:
    total = 0
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        for name in archive.namelist():
            if not parts.search(name):
                continue
            xml = archive.read(name)
            for pattern in patterns:
                for match in pattern.finditer(xml):
                    total += len(_XML_ENTITY.sub("x", match.group(1).decode("utf-8", errors="ignore")))
    return total


def _app_property(content: bytes, tag: bytes) -> Optional[int]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if "docProps/app.xml" not in archive.namelist():
            return None
        match = re.search(rb"<" + tag + rb">(\d+)</" + tag + rb">", archive.read("docProps/app.xml"))
    return int(match.group(1)) if match else None


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _html_text(text: str) -> str:
    parser = _TextExtractor()
    parser.feed(text)
    return "".join(parser.parts)

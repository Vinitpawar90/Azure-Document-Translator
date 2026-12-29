"""Translates the text of a PDF in place, keeping everything else exactly where it is.

Converting a PDF to Word and back (the old route) moved the text but not the pictures,
shapes and lines around it, so translated text ended up on top of them. Here:

1. Each block of text (a paragraph, a heading, a label) is read with its position, font
   size, colour, weight and alignment. In a ruled table each cell is a block of its own:
   a paragraph never runs across a cell's border, and its translation stays in the cell.
2. The blocks are translated with Azure Translator (Text Translation).
3. Only the original text is removed from the page; pictures, shapes and lines stay.
4. Each translation is written into its block's box in the original size and colour.
   A longer translation may use empty space below the block (where the page is plain
   and no other text follows); if it still does not fit, its font is made smaller.

Damaged Hindi/Devanagari text is repaired before translation, as in the Word route:
lines OCR read correctly (pdf_text_fix) replace their broken text, and devanagari_repair's
rules remove doubled signs and stray symbols.
"""
import bisect
import html
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pymupdf

from app.services.text import keep_as_is
from app.services.azure.azure_text_translator import translate_texts
from app.utils import devanagari_repair as dev
from app.utils.locks import MUPDF_LOCK

_LETTER = re.compile(r"[^\W\d_]")  # a letter in any script
_BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demi", re.I)
_ITALIC_FONT = re.compile(r"italic|oblique", re.I)
# Serif only when the font name says so (the PDF's own serif flag is often wrong)
_SERIF_FONT = re.compile(r"(?<!sans)(serif|times|georgia|garamond|cambria|book ?antiqua|palatino|minion)", re.I)

# Text extraction: expand ligatures (ﬁ -> fi) and leave pictures out
_TEXT_FLAGS = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_LIGATURES & ~pymupdf.TEXT_PRESERVE_IMAGES

# Extra room a block may take below itself, as a share of its height (at least 2 lines)
GROW_SHARE = 1.0
# A row of the page counts as plain if its pixels are within this distance (0-255) of the
# background under the original text
PLAIN_TOLERANCE = 30


@dataclass
class _Block:
    page: int
    rect: pymupdf.Rect
    spans: List[pymupdf.Rect]
    text: str
    size: float
    color: Tuple[int, int, int]
    bold: bool
    italic: bool
    serif: bool
    align: str
    line_height: float
    indent: float = 0.0  # left padding of the paragraph's lines after the first
    hang: float = 0.0    # first line's offset from them (negative: hanging, as in lists)
    cell: Optional[pymupdf.Rect] = None  # the table cell holding the block: its text stays inside
    lines: int = 1  # lines of text in the original
    rotate: int = 0  # text turned by 90 (reading upwards), 180 or 270 (downwards) degrees


@dataclass
class InPlaceResult:
    content: bytes
    characters: int            # characters sent to Text Translation
    repaired: bool = False     # damaged Devanagari text was repaired
    still_damaged: bool = False
    cramped: int = 0           # passages set much smaller than the original to fit their space


def translate_pdf_in_place(pdf_bytes: bytes, target_language: str, source_language: Optional[str] = None,
                           replacements: Sequence[Tuple[str, str]] = ()) -> InPlaceResult:
    """Return the PDF with its text translated. replacements: (stored line, correct line)."""
    with MUPDF_LOCK:
        blocks, obstacles, replaced = _read_blocks(pdf_bytes, dict(replacements))

    before = "\n".join(block.text for block in blocks)
    damaged = dev.is_damaged(before)
    if damaged:
        for block in blocks:
            block.text = dev.repair(block.text)
    blocks = [block for block in blocks if _LETTER.search(block.text)]
    if not blocks:
        return InPlaceResult(pdf_bytes, 0)

    translations = translate_texts([block.text for block in blocks], target_language, source_language)

    with MUPDF_LOCK:
        content, cramped = _write(pdf_bytes, blocks, translations, obstacles)
    return InPlaceResult(
        content=content,
        cramped=cramped,
        characters=sum(len(block.text) for block in blocks),
        repaired=damaged or replaced > 0,
        still_damaged=dev.is_damaged("\n".join(block.text for block in blocks)),
    )


# ---------- reading ----------

# A line that starts a list item: "• text", "a) text", "(ii) text", "3. text"
_LIST_MARKER = re.compile(r"^(?:[•●▪◦‣■□►➢✓*–-]|\(?(?:[a-zA-Z]|[ivxIVX]{1,4}|\d{1,3})[.)])\s")
_BULLETS_ONLY = re.compile(r"^[\s•●▪◦‣■□►➢✓*–-]+$")
_PARAGRAPH_END = re.compile(r"[.:;!?।]$")


@dataclass
class _Line:
    rect: pymupdf.Rect
    baseline: float
    text: str
    spans: list
    size: float
    cell: Optional[int] = None  # index of the table cell holding the line, if any
    style: Tuple[bool, bool] = (False, False)  # (bold, italic) of its main span
    tabbed: bool = False  # laid out with tabs or runs of spaces (name ... roll no.): a row on its own
    # left and right ends including spaces (rect covers the letters only): how far apart
    # two pieces of a row are is measured with these
    reach: Optional[Tuple[float, float]] = None

    def ends(self) -> Tuple[float, float]:
        return self.reach or (self.rect.x0, self.rect.x1)


def _style(span) -> Tuple[bool, bool]:
    return (bool(span["flags"] & 16 or _BOLD_FONT.search(span["font"])),
            bool(span["flags"] & 2 or _ITALIC_FONT.search(span["font"])))


def _read_blocks(pdf_bytes: bytes, fixes: Dict[str, str]):
    """(paragraphs to translate, {page: rects of all text}, number of lines replaced).

    PyMuPDF's own blocks do not follow paragraphs (a list item can be split over two
    blocks, or two items share one), so paragraphs are rebuilt from the lines.
    """
    blocks: List[_Block] = []
    obstacles: Dict[int, List[pymupdf.Rect]] = {}
    replaced = 0
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            cells = _table_cells(page)
            lines, markers, fixed = _page_lines(page, fixes, cells)
            replaced += fixed
            # lines listed in keep_as_is.txt (logos, taglines) stay on the page untouched;
            # their place still counts, so no translation grows over them
            kept = [line.rect for line in lines if keep_as_is.keep(line.text)]
            lines = [line for line in lines if not keep_as_is.keep(line.text)]
            paragraphs = _paragraphs(lines, markers, cells, _rulings(page))
            obstacles[page.number] = markers + kept + [_union(p) for p in paragraphs] + _rotated_text(page)
            blocks += _rotated_blocks(page)
            containers = None  # boxes drawn on the page, read only when needed
            columns: Dict[Tuple[int, int], List[Tuple[_Block, bool]]] = {}  # one-line cells, by column
            for paragraph in paragraphs:
                text = _join_lines([line.text for line in paragraph])
                if not _LETTER.search(text):
                    continue  # numbers and symbols only: nothing to translate, keep the original
                cell = _paragraph_cell(paragraph, cells)
                if cell is None and len(paragraph) == 1 and containers is None:
                    containers = _containers(page)
                block = _make_block(page.number, paragraph, text, containers, cell)
                blocks.append(block)
                if cell is not None and len(paragraph) == 1:
                    used = _union(paragraph)
                    full = max(used.x0 - cell.x0, cell.x1 - used.x1) < block.size * 0.8
                    columns.setdefault((round(cell.x0), round(cell.x1)), []).append((block, full))
            for column in columns.values():
                # a cell its text nearly fills shows no alignment: it follows the rest of its column
                aligns = [block.align for block, full in column if not full]
                if aligns:
                    common = max(set(aligns), key=aligns.count)
                    for block, full in column:
                        if full:
                            block.align = common
    return blocks, obstacles, replaced


def _page_lines(page, fixes: Dict[str, str], cells: Sequence[pymupdf.Rect] = ()):
    """Horizontal text lines (top to bottom), rects of lone bullets, lines OCR-fixed.

    A line running across table cells (the PDF sometimes stores a whole row as one line)
    is split into one line per cell.
    """
    lines, markers, fixed = [], [], 0
    blanks: List[Tuple[pymupdf.Rect, float]] = []  # pieces of spaces only (typed tabs), with baseline
    for raw in page.get_text("rawdict", flags=_TEXT_FLAGS)["blocks"]:
        for line in raw.get("lines", []):
            for span in line["spans"]:
                span["text"] = "".join(char["c"] for char in span["chars"])
            if abs(line["dir"][1]) > 0.01 or line["dir"][0] < 0:
                continue  # rotated or vertical: left as it is
            spans = [span for span in line["spans"] if span["text"].strip()]
            typed = "".join(_span_text(span) for span in line["spans"])
            text = re.sub(r"\s+", " ", typed).strip()
            if not spans:
                if line["spans"]:
                    blanks.append((pymupdf.Rect(line["bbox"]), line["spans"][0]["origin"][1]))
                continue
            rect = _inked(line)
            if _BULLETS_ONLY.match(text):
                markers.append(rect)
                continue
            main = max(spans, key=lambda span: len(span["text"].strip()))
            if text in fixes:
                text, fixed = fixes[text], fixed + 1
            elif cells and _crosses_cells(rect, cells):
                lines += _split_by_cells(page, rect, main, cells)
                continue
            band = _text_band(rect, main["origin"][1], main["size"])
            lines.append(_Line(band, main["origin"][1], text, spans, main["size"], _cell_of(rect, cells),
                               _style(main), bool(_TAB_GAP.search(typed.strip())),
                               (line["bbox"][0], line["bbox"][2])))
    lines.sort(key=lambda line: (round(line.baseline), line.rect.x0))
    return _join_row_pieces(lines, blanks), markers, fixed


# a run of 3+ spaces (or a tab) between words: columns typed with the space bar or tab key
_TAB_GAP = re.compile(r"\S(?: {3,}|\t)\S")


def _inked(line) -> pymupdf.Rect:
    """The line's box across its letters only.

    Lines are often pushed into place with leading spaces (a name "centred" with 60 spaces);
    the box PyMuPDF gives starts at the first space, so the translation would start there.
    """
    rect = pymupdf.Rect(line["bbox"])
    inked = [char["bbox"] for span in line["spans"] for char in span["chars"] if char["c"].strip()]
    if not inked:
        return rect
    return pymupdf.Rect(min(b[0] for b in inked), rect.y0, max(b[2] for b in inked), rect.y1)


def _lower_superscripts(lines: List[_Line]) -> None:
    """A superscript stored as a line of its own (a footnote mark) takes the baseline and size
    of the line it is raised above, so it joins that line."""
    largest = max((line.size for line in lines), default=0)
    for small in lines:
        if small.size >= largest * 0.8:
            continue
        for base in lines:
            if base is small or small.size >= base.size * 0.8 or small.cell != base.cell:
                continue
            raised = 0 <= base.baseline - small.baseline <= base.size * 0.6
            beside = (-base.size * 0.3 <= small.rect.x0 - base.rect.x1 <= base.size * 0.6
                      or -base.size * 0.3 <= base.rect.x0 - small.rect.x1 <= base.size * 0.6)
            if raised and beside:
                small.baseline, small.size = base.baseline, base.size
                break


def _join_row_pieces(lines: List[_Line], blanks: Sequence[Tuple[pymupdf.Rect, float]] = ()) -> List[_Line]:
    """Pieces of one line of text, stored apart in the PDF, joined back into one line.

    Design tools often save a line in several pieces (at a superscript, a font change or
    just halfway along). Left apart, each piece is translated alone and written into its
    own small box. Pieces join when they share a baseline and size, sit close together
    and are in the same table cell; a gap of a column gutter or more keeps them apart,
    unless typed spaces fill it (a name, a tab, then its roll number: one row of text).
    """
    def typed_gap(last: _Line, line: _Line) -> bool:
        start, end = last.ends()[1], line.ends()[0]
        if end - start > last.size * 6:
            return False
        return any(abs(baseline - last.baseline) <= last.size * 0.3
                   and blank.x0 >= start - 1 and blank.x1 <= end + 1
                   for blank, baseline in blanks)

    _lower_superscripts(lines)
    # rows: lines whose baselines are within a fifth of the font size of each other
    lines.sort(key=lambda line: line.baseline)
    rows: List[List[_Line]] = []
    for line in lines:
        if rows and abs(line.baseline - rows[-1][0].baseline) <= rows[-1][0].size * 0.2:
            rows[-1].append(line)
        else:
            rows.append([line])

    joined: List[_Line] = []
    for row in rows:
        row.sort(key=lambda line: line.rect.x0)
        pieces: List[_Line] = []
        for line in row:
            last = next((piece for piece in reversed(pieces) if piece.cell == line.cell), None)
            if (last is not None
                    and abs(line.size - last.size) <= last.size * 0.15
                    and not _LIST_MARKER.match(line.text)):
                # close pieces (overlapping ones too) are one line, unless the gap is a column gutter
                if (line.ends()[0] - last.ends()[1] <= last.size * 1.6
                        and not _is_gutter(last.rect.x1, line.rect.x0, last.baseline, last.size, lines)):
                    pieces[pieces.index(last)] = _joined(last, line)
                    continue
                if typed_gap(last, line):  # typed spaces fill the gap: one row of text
                    piece = _joined(last, line)
                    piece.tabbed = True
                    pieces[pieces.index(last)] = piece
                    continue
                pieces.append(line)
            else:
                pieces.append(line)
        joined += pieces
    joined.sort(key=lambda line: (round(line.baseline), line.rect.x0))
    return joined


# lines that must end just left of a strip, and start just right of it, for it to be a gutter
GUTTER_LINES = 4
# how far above and below a gap other lines are looked at, in font sizes
GUTTER_REACH = 15


def _is_gutter(left: float, right: float, baseline: float, size: float, lines: List[_Line]) -> bool:
    """The gap between left and right (letters' edges) is a column gutter, not a gap inside one line.

    A line saved in pieces has its gap wherever the tool cut it. A gutter is one empty strip
    that runs down the page: nearby lines end just left of it and start just right of it,
    and hardly any cross it (two-column papers, newsletters, tables without rules). The two
    columns need not share baselines (a 9 pt abstract beside 10 pt body text). Gutters are
    often narrower than the gap allowed inside a line (a 10 pt paper may leave just 12 pt
    between columns), so the gap's width alone cannot tell.
    """
    if right - left < size * 0.6:
        return False  # about a word space: always one line
    middle = (left + right) / 2
    # lines are sorted by baseline: only the window around this one is looked at
    first = bisect.bisect_left(lines, baseline - size * GUTTER_REACH, key=lambda line: line.baseline)
    last = bisect.bisect_right(lines, baseline + size * GUTTER_REACH, key=lambda line: line.baseline)
    near = [line for line in lines[first:last] if abs(line.size - size) <= size * 0.35]
    ends = [line.rect.x1 for line in near if line.rect.x1 <= middle and middle - line.rect.x1 < size * 4]
    starts = [line.rect.x0 for line in near if line.rect.x0 >= middle and line.rect.x0 - middle < size * 4]
    if len(ends) < GUTTER_LINES or len(starts) < GUTTER_LINES:
        return False
    if min(starts) - max(ends) < size * 0.6:
        return False  # the gaps of the lines around do not leave one strip open
    # a full-width line or two (a caption, a rule of text) may cross a real gutter; the words
    # of a single column cross any gap of their own on most rows
    crossing = sum(1 for line in near if line.rect.x0 < middle < line.rect.x1)
    return crossing * 3 < min(len(ends), len(starts))


def _joined(last: _Line, line: _Line) -> _Line:
    """Two pieces of one line as one line."""
    rect, spans = last.rect | line.rect, last.spans + line.spans
    reach = (min(last.ends()[0], line.ends()[0]), max(last.ends()[1], line.ends()[1]))
    if line.text == last.text and abs(line.rect.x0 - last.rect.x0) < last.size * 0.5:
        # the same text drawn twice (a fake bold or a shadow): remove both, write it once
        return _Line(rect, last.baseline, last.text, spans, last.size, last.cell, last.style, last.tabbed, reach)
    gap = line.ends()[0] - last.ends()[1]
    # a superscript or a piece cut inside a word follows on directly
    superscript = line.spans[0]["size"] < line.size * 0.8
    glue = "" if gap < last.size * 0.15 or superscript or line.text[:1] in ",.;:)%" else " "
    return _Line(rect, last.baseline, last.text + glue + line.text, spans, last.size, last.cell,
                 last.style, last.tabbed or line.tabbed, reach)


def _text_band(rect: pymupdf.Rect, baseline: float, size: float) -> pymupdf.Rect:
    """The line's box, from its baseline and font size rather than the font's own line box.

    Some fonts (Devanagari ones especially) report line boxes nearly twice the font size,
    so the boxes of lines one under the other overlap, and no rule could keep their
    translations apart. The text's removal uses the spans, not this box.
    """
    return pymupdf.Rect(rect.x0, max(rect.y0, baseline - size * 1.0), rect.x1, min(rect.y1, baseline + size * 0.35))


def _crosses_cells(rect: pymupdf.Rect, cells: Sequence[pymupdf.Rect]) -> bool:
    """rect runs over a cell's left or right border (in the cell's band of the page)."""
    middle = (rect.y0 + rect.y1) / 2
    return any(cell.y0 < middle < cell.y1 and (rect.x0 + 1 < x < rect.x1 - 1)
               for cell in cells for x in (cell.x0, cell.x1))


def _split_by_cells(page, rect: pymupdf.Rect, main, cells: Sequence[pymupdf.Rect]) -> List[_Line]:
    """One line per cell, from the characters of a line that runs across cells."""
    groups: Dict[Optional[int], list] = {}
    raw = page.get_text("rawdict", clip=rect + (-1, -1, 1, 1), flags=_TEXT_FLAGS)
    for block in raw["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for char in span["chars"]:
                    box = pymupdf.Rect(char["bbox"])
                    if (box.y0 + box.y1) / 2 < rect.y0 or (box.y0 + box.y1) / 2 > rect.y1:
                        continue
                    groups.setdefault(_cell_of(box, cells), []).append((box, char["c"], span))
    lines = []
    for cell, chars in groups.items():
        chars.sort(key=lambda item: item[0].x0)
        text = re.sub(r"\s+", " ", "".join(c for _, c, _ in chars)).strip()
        own = _cell_spans(chars)
        main = max(own, key=lambda span: len(span["text"]), default=main)
        if "rupee" in main["font"].lower():
            text = text.replace("`", "₹")
        inked = [box for box, c, _ in chars if c.strip()]
        if not text or not inked:
            continue
        box = pymupdf.Rect(inked[0])
        for other in inked[1:]:
            box |= other
        box = _text_band(pymupdf.Rect(box.x0, rect.y0, box.x1, rect.y1), main["origin"][1], main["size"])
        lines.append(_Line(box, main["origin"][1], text, own, main["size"], cell, _style(main)))
    return lines


def _cell_spans(chars) -> list:
    """The parts of a row's spans inside one cell, from its (box, character, span) items.

    Only these are removed with the cell's text: a cell of numbers beside it is not
    translated, so it must stay on the page.
    """
    parts: Dict[int, dict] = {}
    for box, char, span in chars:
        if not char.strip():
            continue
        part = parts.setdefault(id(span), {**span, "text": "", "bbox": pymupdf.Rect(box)})
        part["text"] += char
        part["bbox"] |= box
    return list(parts.values())


def _span_text(span) -> str:
    # Old "Rupee" fonts (RupeeForadian, ...) draw ₹ for the ` key
    if "rupee" in span["font"].lower():
        return span["text"].replace("`", "₹")
    return span["text"]


# reading direction of a line -> the turn that writes text that way (insert_htmlbox's rotate)
_TURNS = {(0, -1): 90, (-1, 0): 180, (0, 1): 270}


def _turn(direction) -> Optional[int]:
    """90, 180 or 270 for text turned a quarter, a half or three quarters; None otherwise
    (straight text, and slanted text such as a diagonal watermark, which is left as it is)."""
    x, y = direction
    for (tx, ty), turn in _TURNS.items():
        if abs(x - tx) < 0.02 and abs(y - ty) < 0.02:
            return turn
    return None


def _rotated_blocks(page) -> List[_Block]:
    """Lines turned by a quarter, a half or three quarters (column headings standing on end,
    labels along a side), each a block of its own, translated and written the same way round."""
    blocks = []
    for raw in page.get_text("rawdict", flags=_TEXT_FLAGS)["blocks"]:
        for line in raw.get("lines", []):
            turn = _turn(line["dir"])
            if turn is None:
                continue
            for span in line["spans"]:
                span["text"] = "".join(char["c"] for char in span["chars"])
            spans = [span for span in line["spans"] if span["text"].strip()]
            text = re.sub(r"\s+", " ", "".join(span["text"] for span in line["spans"])).strip()
            if not spans or not _LETTER.search(text) or keep_as_is.keep(text):
                continue
            main = max(spans, key=lambda span: len(span["text"].strip()))
            color = main["color"]
            blocks.append(_Block(
                page=page.number, rect=pymupdf.Rect(line["bbox"]),
                spans=[pymupdf.Rect(span["bbox"]) for span in spans], text=text, size=main["size"],
                color=((color >> 16) & 255, (color >> 8) & 255, color & 255),
                bold=bool(main["flags"] & 16 or _BOLD_FONT.search(main["font"])),
                italic=bool(main["flags"] & 2 or _ITALIC_FONT.search(main["font"])),
                serif=bool(_SERIF_FONT.search(main["font"])),
                align="left", line_height=1.15, lines=1, rotate=turn,
            ))
    return blocks


def _rotated_text(page) -> List[pymupdf.Rect]:
    return [pymupdf.Rect(line["bbox"])
            for raw in page.get_text("dict", flags=_TEXT_FLAGS)["blocks"]
            for line in raw.get("lines", [])
            if abs(line["dir"][1]) > 0.01 or line["dir"][0] < 0]


def _table_cells(page) -> List[pymupdf.Rect]:
    """Cells of the ruled tables on the page (at least 2 rows and 2 columns).

    A one-cell "table" is usually a frame round the page or a box, not a table.
    """
    try:
        try:
            # Ruled lines only: PyMuPDF 1.28+ otherwise first asks its layout analyser, and
            # drops every ruled table that analyser does not recognise
            found = page.find_tables(use_layout=False).tables
        except TypeError:  # older PyMuPDF: line-based already
            found = page.find_tables().tables
    except Exception:
        return []  # a table finder failure must not stop the translation
    limit = page.rect.width * page.rect.height / 2
    cells = []
    for table in found:
        if table.row_count < 2 or table.col_count < 2:
            continue
        for cell in table.cells:
            if cell is None:
                continue  # part of a merged cell
            rect = pymupdf.Rect(cell)
            if rect.width > 2 and rect.height > 2 and rect.width * rect.height < limit:
                cells.append(rect)
    return cells


def _cell_of(rect: pymupdf.Rect, cells: List[pymupdf.Rect]) -> Optional[int]:
    """The smallest cell holding the middle of rect."""
    middle = pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
    holders = [i for i, cell in enumerate(cells) if cell.contains(middle)]
    return min(holders, key=lambda i: cells[i].width * cells[i].height) if holders else None


def _rulings(page) -> List[Tuple[float, float, float]]:
    """Horizontal lines drawn on the page, as (y, x0, x1): table rows and separators."""
    rulings = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return rulings
    for drawing in drawings:
        for item in drawing["items"]:
            if item[0] == "l":
                a, b = item[1], item[2]
                if abs(a.y - b.y) < 1 and abs(a.x - b.x) > 4:
                    rulings.append(((a.y + b.y) / 2, min(a.x, b.x), max(a.x, b.x)))
            elif item[0] == "re":
                rect = pymupdf.Rect(item[1])
                if rect.width <= 4:
                    continue
                if rect.height < 2:  # a thin filled bar drawn as a line
                    rulings.append(((rect.y0 + rect.y1) / 2, rect.x0, rect.x1))
                elif drawing.get("color") is not None:  # an outlined box: its top and bottom edges
                    rulings += [(rect.y0, rect.x0, rect.x1), (rect.y1, rect.x0, rect.x1)]
    return rulings


def _ruled_apart(upper: _Line, lower: _Line, rulings) -> bool:
    """A drawn line between two text lines that runs past both of them, as a table border does.

    An underline is no wider than its text, so it does not count.
    """
    left = min(upper.rect.x0, lower.rect.x0) - 1
    right = max(upper.rect.x1, lower.rect.x1) + 1
    top = (upper.rect.y0 + upper.rect.y1) / 2
    bottom = (lower.rect.y0 + lower.rect.y1) / 2
    return any(top < y < bottom and x0 < left and x1 > right for y, x0, x1 in rulings)


def _separated(upper: _Line, lower: _Line, cells: Sequence[pymupdf.Rect], rulings) -> bool:
    """The two lines are in different table cells, or a drawn line runs between them.

    Two cells of one column without a drawn border between them (only a change of
    background, which the table finder also takes for a border) may hold one paragraph.
    """
    if _ruled_apart(upper, lower, rulings):
        return True
    if upper.cell == lower.cell:
        return False
    if upper.cell is None or lower.cell is None:
        return True  # one inside a table, one outside
    a, b = cells[upper.cell], cells[lower.cell]
    return abs(a.x0 - b.x0) > 2 or abs(a.x1 - b.x1) > 2  # not the same column


def _paragraph_cell(paragraph: List[_Line], cells: Sequence[pymupdf.Rect]) -> Optional[pymupdf.Rect]:
    """The cell (or the cells of one column, together) holding the paragraph."""
    held = [cells[line.cell] for line in paragraph if line.cell is not None]
    if not held:
        return None
    rect = pymupdf.Rect(held[0])
    for cell in held[1:]:
        rect |= cell
    return rect


def _paragraphs(lines: List[_Line], markers: List[pymupdf.Rect], cells: Sequence[pymupdf.Rect] = (),
                rulings=()) -> List[List[_Line]]:
    paragraphs: List[List[_Line]] = []
    body = _body_size(lines)
    # lines that share their row with other text (items laid side by side, as in a footer)
    in_rows = set()
    by_baseline = sorted(lines, key=lambda line: line.baseline)
    for a, b in zip(by_baseline, by_baseline[1:]):
        if b.baseline - a.baseline <= max(a.size, b.size) * 0.3:
            in_rows.update((id(a), id(b)))
    for line in lines:
        target = None
        if not _starts_item(line, markers):
            for paragraph in reversed(paragraphs[-12:]):  # recent ones: nearby columns
                if _separated(paragraph[-1], line, cells, rulings):
                    continue  # never across a table cell's border
                if (_continues(paragraph, line, body, in_rows)
                        and not _line_between(paragraph[-1], line, lines)):
                    target = paragraph
                    break
        if target is None:
            paragraphs.append([line])
        else:
            target.append(line)
    return paragraphs


def _line_between(upper: _Line, lower: _Line, lines: List[_Line]) -> bool:
    """Another line sits between the two, under both (a paragraph never jumps over a line)."""
    left, right = max(upper.rect.x0, lower.rect.x0), min(upper.rect.x1, lower.rect.x1)
    return any(upper.baseline < other.baseline < lower.baseline
               and other.rect.x0 < right and other.rect.x1 > left
               for other in lines if other is not upper and other is not lower)


def _starts_item(line: _Line, markers: List[pymupdf.Rect]) -> bool:
    if _LIST_MARKER.match(line.text):
        return True
    # a lone bullet on the same baseline, just left of the line
    return any(abs((m.y0 + m.y1) / 2 - (line.rect.y0 + line.rect.y1) / 2) < line.size * 0.5
               and m.x1 <= line.rect.x0 + 1 and line.rect.x0 - m.x1 < line.size * 3 for m in markers)


# a line wholly in brackets: "(Academic Year: 2025-26)", an aside of its own
_BRACKETED = re.compile(r"^\(.*\)$")


def _body_size(lines: List[_Line]) -> float:
    """The font size most of the page's text is set in."""
    weight: Dict[float, int] = {}
    for line in lines:
        weight[round(line.size, 1)] = weight.get(round(line.size, 1), 0) + len(line.text)
    return max(weight, key=weight.get) if weight else 0.0


def _continues(paragraph: List[_Line], line: _Line, body: float = 0.0, in_rows=frozenset()) -> bool:
    last = paragraph[-1]
    size = last.size
    if abs(line.size - size) > size * 0.15:
        return False
    if last.tabbed or line.tabbed or _BRACKETED.match(line.text):
        return False  # rows laid out with tabs, and bracketed asides, stand alone
    if (_centred_run(paragraph, line)
            # a sentence broken over centred lines (a title page): one paragraph, so it is
            # translated whole, not line by line. Title pages leave wider gaps between lines.
            # Centred lines larger than the body text are headings stacked up, each on its own.
            and size <= body * 1.1
            and id(last) not in in_rows and id(line) not in in_rows
            and line.style == last.style
            and abs(line.size - size) <= size * 0.05  # an address under a name is set smaller
            and 0 < line.baseline - last.baseline <= size * 3.0
            and not _PARAGRAPH_END.search(last.text)):
        return True
    if not 0 < line.baseline - last.baseline <= size * 1.75:
        return False
    left = min(item.rect.x0 for item in paragraph)
    right = max(item.rect.x1 for item in paragraph)
    if line.rect.x0 < left - size * 0.5 or line.rect.x0 > last.rect.x0 + size * 3 or line.rect.x0 >= right:
        return False
    # the previous line stopped well short of the column and closed a sentence
    width = max(right, line.rect.x1) - left
    short = last.rect.x1 < max(right, line.rect.x1) - max(size * 2, width * 0.12)
    return not (short and _PARAGRAPH_END.search(last.text))


def _centred_run(paragraph: List[_Line], line: _Line) -> bool:
    """The paragraph's lines and this one share a centre but not a left edge: centred text."""
    items = paragraph + [line]
    tolerance = max(2.0, line.size * 0.5)
    middles = [(item.rect.x0 + item.rect.x1) / 2 for item in items]
    lefts = [item.rect.x0 for item in items]
    return max(middles) - min(middles) <= tolerance and max(lefts) - min(lefts) > tolerance


def _union(paragraph: List[_Line]) -> pymupdf.Rect:
    rect = pymupdf.Rect(paragraph[0].rect)
    for line in paragraph[1:]:
        rect |= line.rect
    return rect


def _make_block(page_number: int, paragraph: List[_Line], text: str, containers,
                cell: Optional[pymupdf.Rect] = None) -> _Block:
    spans = [span for line in paragraph for span in line.spans]
    main = max(spans, key=lambda span: len(span["text"].strip()))
    rect = _union(paragraph)
    boxes = [line.rect for line in paragraph]
    align = _alignment(boxes, main["size"])
    indent = hang = 0.0
    if len(paragraph) > 1 and align in ("left", "justify"):
        rest = min(box.x0 for box in boxes[1:])
        indent, hang = rest - rect.x0, boxes[0].x0 - rest  # hang < 0: hanging first line
    if cell is not None:
        rect, align = _fit_to_cell(rect, align, main["size"], cell, single=len(paragraph) == 1)
    elif len(paragraph) == 1 and containers:
        rect, align = _fit_to_container(rect, align, main["size"], containers)
    color = main["color"]
    return _Block(
        page=page_number,
        rect=rect,
        spans=[pymupdf.Rect(span["bbox"]) for span in spans],
        text=text,
        size=main["size"],
        color=((color >> 16) & 255, (color >> 8) & 255, color & 255),
        bold=bool(main["flags"] & 16 or _BOLD_FONT.search(main["font"])),
        italic=bool(main["flags"] & 2 or _ITALIC_FONT.search(main["font"])),
        serif=bool(_SERIF_FONT.search(main["font"])),
        align=align,
        line_height=_line_height([line.baseline for line in paragraph], main["size"]),
        indent=indent,
        hang=hang,
        cell=cell,
        lines=len(paragraph),
    )


def _join_lines(texts: List[str]) -> str:
    """One paragraph from its lines, re-joining words hyphenated at a line end."""
    text = ""
    for line in texts:
        if text.endswith("-") and len(text) > 1 and text[-2].isalpha() and line[:1].islower():
            text = text[:-1] + line
        else:
            text = f"{text} {line}" if text else line
    return re.sub(r"\s+", " ", text).strip()


def _alignment(boxes: List[pymupdf.Rect], size: float) -> str:
    if len(boxes) < 2:
        return "left"
    tolerance = max(2.0, size * 0.3)
    lefts = [box[0] for box in boxes]
    rights = [box[2] for box in boxes]
    centers = [(box[0] + box[2]) / 2 for box in boxes]
    spread = lambda values: max(values) - min(values)
    if spread(lefts) <= tolerance:
        # full lines end at the same place too (the last one is short): justified
        if len(boxes) > 2 and spread(rights[:-1]) <= tolerance:
            return "justify"
        return "left"
    if spread(centers) <= max(tolerance, size * 0.5):  # the same tolerance that joined them
        return "center"
    if spread(rights) <= tolerance:
        return "right"
    return "left"


def _line_height(baselines: List[float], size: float) -> float:
    if len(baselines) < 2 or size <= 0:
        return 1.2
    gaps = [b - a for a, b in zip(baselines, baselines[1:]) if b > a]
    if not gaps:
        return 1.2
    return min(1.8, max(1.0, (sum(gaps) / len(gaps)) / size))


def _containers(page) -> List[pymupdf.Rect]:
    """Boxes drawn on the page (labels, buttons, ribbons), smaller than half the page."""
    limit = page.rect.width * page.rect.height / 2
    boxes = []
    for drawing in page.get_drawings():
        rect = pymupdf.Rect(drawing["rect"])
        if rect.width > 4 and rect.height > 4 and rect.width * rect.height < limit:
            boxes.append(rect)
    return boxes


def _fit_to_container(rect, align: str, size: float, containers):
    """A one-line label centred in a drawn box is centred, and may use the box's width."""
    holders = [box for box in containers if (box + (-1, -1, 1, 1)).contains(rect)]
    if not holders:
        return rect, align
    box = min(holders, key=lambda b: b.width * b.height)
    if abs((rect.x0 + rect.x1) / 2 - (box.x0 + box.x1) / 2) > max(3.0, box.width * 0.08):
        return rect, align
    pad = max(2.0, min(rect.x0 - box.x0, box.x1 - rect.x1, size * 0.6))
    return pymupdf.Rect(box.x0 + pad, rect.y0, box.x1 - pad, rect.y1), "center"


def _fit_to_cell(rect, align: str, size: float, cell: pymupdf.Rect, single: bool):
    """Text in a table cell may use the cell's full width; centred text stays centred.

    A one-line cell's alignment comes from where it sits in the cell; a longer paragraph
    keeps the alignment of its lines.
    """
    left, right = rect.x0 - cell.x0, cell.x1 - rect.x1
    pad = max(1.5, min(left, right, size * 0.6))
    tolerance = max(3.0, cell.width * 0.08)
    if single:
        if abs(left - right) <= tolerance:
            align = "center"  # centred in the cell (a one-line label reads as "left" otherwise)
        elif left > right + tolerance:
            align = "right"  # numbers and amounts set to the right of the cell
        else:
            align = "left"
    return pymupdf.Rect(cell.x0 + pad, rect.y0, cell.x1 - pad, rect.y1), align


# ---------- writing ----------

# A passage set smaller than this share of its original size counts as cramped (the user is told)
CRAMPED_SCALE = 0.65


def _write(pdf_bytes: bytes, blocks: List[_Block], translations: List[str], obstacles) -> Tuple[bytes, int]:
    """(the translated PDF, number of passages that had to be set much smaller to fit).

    Every page goes through the same safeguards, whatever the document:
    1. the original text of each block is removed, then the page is checked again and any
       letter that escaped (fonts with odd metrics) is removed too;
    2. every block's box is worked out first, then boxes that grew into each other are cut
       back, so no two translations can overlap;
    3. each translation is written into its box, shrinking only if it must.
    """
    by_page: Dict[int, List[Tuple[_Block, str]]] = {}
    for block, text in zip(blocks, translations):
        by_page.setdefault(block.page, []).append((block, text.strip() or block.text))

    cramped = 0
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        for number, items in by_page.items():
            page = doc[number]
            _remove_text(page, [block for block, _ in items])
            bare = _pixels(page)  # the page without the text, 1 pixel per point
            others = obstacles.get(number, [])
            graphics = _graphics(page)
            boxes = []
            for block, _ in items:
                if block.rotate:  # turned text keeps its own box: the space around it is not measured
                    boxes.append(pymupdf.Rect(block.rect))
                    continue
                rect = _widen(block, others, graphics, page.rect) if block.lines == 1 and block.cell is None else block.rect
                box = _room(block, bare, others, page.rect, rect)
                if block.lines == 1 and block.cell is None:
                    box = _lift(block, box, others, graphics, page.rect)
                # a little extra width: the replacement font is not exactly as wide as the original
                boxes.append(pymupdf.Rect(box.x0, box.y0, min(page.rect.x1, box.x1 + block.size * 0.15), box.y1))
            boxes = _separate([block for block, _ in items], boxes)
            inside = page.rect + (2, 2, -2, -2)
            boxes = [box & inside if not (box & inside).is_empty else box for box in boxes]  # never off the page
            for (block, text), box in zip(items, boxes):
                if _insert(page, box, text, block) < CRAMPED_SCALE:
                    cramped += 1
        # every text box embeds its own copy of the font: keep one, and only the letters used
        try:
            doc.subset_fonts()
        except Exception:
            pass  # unusual fonts: the file is just larger
        return doc.tobytes(garbage=4, deflate=True), cramped
    finally:
        doc.close()


def _remove_text(page, blocks: List[_Block]) -> None:
    """Remove the original text of the blocks; then anything of it still there."""
    def redact(rects):
        for rect, size, turned in rects:
            # the middle band: catches its own letters, not the lines around it. A little wider
            # than the text: broken Devanagari fonts give some vowel signs no width, at the edge.
            # Across a line standing on end (turned 90 or 270 degrees) the band runs the other way.
            if turned:
                band, reach = rect.width * 0.25, size * 0.25
                area = pymupdf.Rect(rect.x0 + band, rect.y0 - reach, rect.x1 - band, rect.y1 + reach)
            else:
                band, reach = rect.height * 0.25, size * 0.25
                area = pymupdf.Rect(rect.x0 - reach, rect.y0 + band, rect.x1 + reach, rect.y1 - band)
            page.add_redact_annot(area, fill=False)
        page.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_NONE,
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
            text=pymupdf.PDF_REDACT_TEXT_REMOVE,
        )

    spans = [(span, block.size, block.rotate in (90, 270)) for block in blocks for span in block.spans]
    redact(spans)
    leftovers = []
    for word in page.get_text("words"):
        rect = pymupdf.Rect(word[:4])
        middle = pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
        holder = next(((size, turned) for span, size, turned in spans
                       if (span + (-1, -1, 1, 1)).contains(middle)), None)
        if holder is not None:
            leftovers.append((rect, *holder))
    if leftovers:
        redact(leftovers)


def _separate(blocks: List[_Block], boxes: List[pymupdf.Rect]) -> List[pymupdf.Rect]:
    """Cut back boxes that grew into each other, so no two translations overlap.

    A box only gives up what it grew beyond its own original text, never the text's own
    place; of two overlapping boxes, the one that grew more gives way.
    """
    boxes = [pymupdf.Rect(box) for box in boxes]
    for _ in range(3):
        changed = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                overlap = boxes[i] & boxes[j]
                if overlap.is_empty or overlap.width < 0.5 or overlap.height < 0.5:
                    continue
                grown = lambda k: boxes[k].get_area() - blocks[k].rect.get_area()
                k, other = (i, j) if grown(i) >= grown(j) else (j, i)
                cut = _cut_back(boxes[k], blocks[k], boxes[other])
                if cut is None and grown(other) > 0:
                    k, other = other, k
                    cut = _cut_back(boxes[k], blocks[k], boxes[other])
                if cut is None:
                    # the blocks' own text overlapped (a misread layout): give way anyway, the
                    # smaller block's text is set smaller, never written over the other
                    k, other = (i, j) if blocks[i].rect.get_area() <= blocks[j].rect.get_area() else (j, i)
                    cut = _force_apart(boxes[k], boxes[other])
                    if cut is None:  # the smaller lies wholly inside the larger: the larger gives way
                        k, other = other, k
                        cut = _force_apart(boxes[k], boxes[other])
                if cut is not None:
                    boxes[k] = cut
                    changed = True
        if not changed:
            break
    return boxes


def _cut_back(box: pymupdf.Rect, block: _Block, against: pymupdf.Rect) -> Optional[pymupdf.Rect]:
    """The largest version of box, still holding the block's own text, clear of `against`."""
    own, gap = block.rect, block.size * 0.2
    options = []
    if against.x0 >= own.x1 - 1:
        options.append(pymupdf.Rect(box.x0, box.y0, max(own.x1, against.x0 - gap), box.y1))
    if against.x1 <= own.x0 + 1:
        options.append(pymupdf.Rect(min(own.x0, against.x1 + gap), box.y0, box.x1, box.y1))
    if against.y0 >= own.y1 - 1:
        options.append(pymupdf.Rect(box.x0, box.y0, box.x1, max(own.y1, against.y0 - gap)))
    if against.y1 <= own.y0 + 1:
        options.append(pymupdf.Rect(box.x0, min(own.y0, against.y1 + gap), box.x1, box.y1))
    options = [o for o in options if (o & against).is_empty or (o & against).width < 0.5 or (o & against).height < 0.5]
    if not options:
        return None
    best = max(options, key=lambda o: o.get_area())
    if block.align == "center":  # stay centred on the original text
        grow = max(0.0, min(own.x0 - best.x0, best.x1 - own.x1))
        best = pymupdf.Rect(own.x0 - grow, best.y0, own.x1 + grow, best.y1)
    return best


def _force_apart(box: pymupdf.Rect, against: pymupdf.Rect) -> Optional[pymupdf.Rect]:
    """The largest part of box beside, above or below `against` (its own text place or not)."""
    options = [
        pymupdf.Rect(box.x0, box.y0, min(box.x1, against.x0), box.y1),
        pymupdf.Rect(max(box.x0, against.x1), box.y0, box.x1, box.y1),
        pymupdf.Rect(box.x0, box.y0, box.x1, min(box.y1, against.y0)),
        pymupdf.Rect(box.x0, max(box.y0, against.y1), box.x1, box.y1),
    ]
    options = [o for o in options if o.width >= 2 and o.height >= 2]
    return max(options, key=lambda o: o.get_area()) if options else None


def _pixels(page) -> np.ndarray:
    pix = page.get_pixmap(dpi=72, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].astype(np.int16)


def _graphics(page) -> List[pymupdf.Rect]:
    """Rects of the lines, shapes and pictures on the page."""
    rects = []
    try:
        rects += [pymupdf.Rect(d["rect"]) for d in page.get_drawings()]
        rects += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    except Exception:
        pass
    return [r for r in rects if r.width > 0 or r.height > 0]


def _widen(block: _Block, others: List[pymupdf.Rect], graphics: List[pymupdf.Rect],
           page_rect: pymupdf.Rect) -> pymupdf.Rect:
    """A one-line block's box, widened sideways into the empty space beside it.

    A translation is often longer than the original; without this a heading or a short
    line wraps under itself, onto the text below. Left-aligned text grows to the right,
    right-aligned to the left, centred text on both sides alike. It stops at other text,
    at lines, shapes and pictures beside it, at the edge of a box round it, and at the
    page's text margins.
    """
    rect = block.rect
    gap = block.size * 0.6
    texts = [o for o in others if not rect.contains(o)]
    # the page's margins: as far as its text, lines and pictures reach, inside the page
    edge = block.size
    # (a page number or a mark in the margin is not where the text ends)
    content = [o for o in others + graphics
               if o.get_area() < page_rect.get_area() * 0.9 and o.width > block.size * 2]
    left = max(page_rect.x0 + edge, min([o.x0 for o in content] + [rect.x0]))
    right = min(page_rect.x1 - edge, max([o.x1 for o in content] + [rect.x1]))
    # (the widest line of a centred page is its own margin: it counts if it starts well in from the edge)
    inside = rect.x0 - left > block.size * 2 or rect.x0 - page_rect.x0 > page_rect.width * 0.2
    if block.align == "left" and inside and _on_axis(rect, block.size, others, page_rect, (left + right) / 2):
        block.align = "center"  # a line in the middle of the page (a title page): it stays centred
    top, bottom = rect.y0 + rect.height * 0.2, rect.y1 - rect.height * 0.2
    walls = 0  # sides with something beside the text (not just the margin)
    for other in texts + graphics:
        if other.y1 <= top or other.y0 >= bottom:
            continue  # above or below the line
        if (other + (-1, -1, 1, 1)).contains(rect):
            left, right = max(left, other.x0 + gap / 2), min(right, other.x1 - gap / 2)  # a box round it
        elif other.x1 <= rect.x0 + 1:
            if other.x1 + gap > left:
                left, walls = other.x1 + gap, walls | 1
        elif other.x0 >= rect.x1 - 1:
            if other.x0 - gap < right:
                right, walls = other.x0 - gap, walls | 2
        # anything else overlaps the text itself (an underline, a highlight): no limit
    left, right = min(left, rect.x0), max(right, rect.x1)
    if walls == 3 and abs((rect.x0 - left) - (right - rect.x1)) <= max(6.0, (right - left) * 0.1):
        block.align = "center"  # a heading between two rules (or two labels): it stays centred
    if block.align == "center":
        grow = min(rect.x0 - left, right - rect.x1)
        return pymupdf.Rect(rect.x0 - grow, rect.y0, rect.x1 + grow, rect.y1)
    if block.align == "right":
        return pymupdf.Rect(left, rect.y0, rect.x1, rect.y1)
    return pymupdf.Rect(rect.x0, rect.y0, right, rect.y1)


def _on_axis(rect: pymupdf.Rect, size: float, others: List[pymupdf.Rect], page_rect: pymupdf.Rect,
             text_middle: float) -> bool:
    """The line is centred: on the middle of the page's text or of the page, or on a middle
    line it shares with at least two other lines that start elsewhere (the axis of a title
    page; a column of labels of one width shares a middle too, but also a left edge)."""
    tolerance = max(3.0, size * 0.5)
    middle = (rect.x0 + rect.x1) / 2
    if abs(middle - text_middle) <= tolerance or abs(middle - (page_rect.x0 + page_rect.x1) / 2) <= tolerance:
        return True
    shared = sum(1 for other in others
                 if not rect.contains(other) and other.width > size * 2
                 and abs((other.x0 + other.x1) / 2 - middle) <= tolerance
                 and abs(other.x0 - rect.x0) > tolerance)
    return shared >= 2


def _lift(block: _Block, box: pymupdf.Rect, others: List[pymupdf.Rect], graphics: List[pymupdf.Rect],
          page_rect: pymupdf.Rect) -> pymupdf.Rect:
    """A one-line box too short for the replacement font's letters (Devanagari needs more
    height than Latin), raised a little into free space above, so the text need not shrink.

    Lines set close together leave no room below a line; there is often some above it.
    """
    need = block.size * 1.4 - box.height
    if need <= 0:
        return box
    top = box.y0 - need
    for other in others + graphics:
        if (other.y1 <= box.y0 + 1 and other.x0 < box.x1 and other.x1 > box.x0
                and not block.rect.contains(other) and other.get_area() < page_rect.get_area() * 0.9):
            top = max(top, other.y1 + 1)
    return pymupdf.Rect(box.x0, max(page_rect.y0, min(box.y0, top)), box.x1, box.y1)


def _room(block: _Block, bare: np.ndarray, others: List[pymupdf.Rect], page_rect,
          rect: Optional[pymupdf.Rect] = None) -> pymupdf.Rect:
    """The block's box (or `rect`, a widened one), extended down over plain background
    that no other text uses.

    In a table cell: down to the cell's bottom border, and never further.
    """
    rect = rect or block.rect
    if block.cell is not None:
        return pymupdf.Rect(rect.x0, rect.y0, rect.x1, max(rect.y1, block.cell.y1 - 1))
    limit = min(page_rect.y1 - 6, rect.y1 + max(rect.height * GROW_SHARE, block.size * block.line_height * 2))
    for other in others:
        # any other text whose middle is below this block's top and that shares its columns
        if (other.y0 + other.y1) / 2 > rect.y0 + 1 and other.x0 < rect.x1 and other.x1 > rect.x0 \
                and not block.rect.contains(other):
            limit = min(limit, other.y0 - max(1.0, block.size * 0.3))  # keep a little gap
    if limit <= rect.y1:
        return rect

    h, w, _ = bare.shape
    x0, x1 = max(0, int(rect.x0)), min(w, int(rect.x1) + 1)
    y0, y1 = max(0, int(rect.y0)), min(h, int(rect.y1) + 1)
    if x1 <= x0 or y1 <= y0:
        return rect
    background = np.median(bare[y0:y1, x0:x1].reshape(-1, 3), axis=0)

    bottom = rect.y1
    for y in range(int(rect.y1), min(h, int(limit))):
        row = bare[y, x0:x1]
        if np.mean(np.abs(row - background).max(axis=1) > PLAIN_TOLERANCE) > 0.02:
            break
        bottom = y + 1
    return pymupdf.Rect(rect.x0, rect.y0, rect.x1, max(rect.y1, bottom))


def _insert(page, box: pymupdf.Rect, text: str, block: _Block) -> float:
    css = (
        "* { margin: 0; padding: 0; } "
        f"body {{ font-family: {'serif' if block.serif else 'sans-serif'}; font-size: {block.size:.2f}px; "
        f"line-height: {block.line_height:.2f}; color: rgb{block.color}; text-align: {block.align}; "
        f"font-weight: {'bold' if block.bold else 'normal'}; font-style: {'italic' if block.italic else 'normal'}; "
        f"padding-left: {max(0.0, block.indent):.1f}px; text-indent: {block.hang:.1f}px; }}"
    )
    if block.lines == 1 and block.align == "center" and not block.rotate:
        # a one-line centred heading or label: a box one line tall, so it shrinks to fit rather
        # than wrapping onto the text below (PyMuPDF shrinks text only to fit a box's height)
        # (plus whatever _lift raised it by)
        lifted = max(0.0, block.rect.y0 - box.y0)
        box = pymupdf.Rect(box.x0, box.y0, box.x1,
                           min(box.y1, box.y0 + max(block.rect.height + lifted, block.size * 1.3)))
    turn = block.rotate
    spare, scale = page.insert_htmlbox(box, html.escape(text), css=css, scale_low=0, overlay=True, rotate=turn)
    if spare < 0:
        # it did not fit at any size and nothing was written: never leave a passage out,
        # try again plainly (no indents, tight lines), then in a box at least one line tall
        plain = (f"* {{ margin: 0; padding: 0; }} body {{ font-family: sans-serif; font-size: {block.size:.2f}px; "
                 f"line-height: 1; color: rgb{block.color}; text-align: left; }}")
        spare, scale = page.insert_htmlbox(box, html.escape(text), css=plain, scale_low=0, overlay=True, rotate=turn)
        if spare < 0:
            tall = pymupdf.Rect(box.x0, box.y0, max(box.x1, box.x0 + block.size * 4),
                                max(box.y1, box.y0 + block.size * 1.2))
            spare, scale = page.insert_htmlbox(tall, html.escape(text), css=plain, scale_low=0, overlay=True,
                                               rotate=turn)
        return min(scale, 0.0) if spare < 0 else min(scale, CRAMPED_SCALE - 0.01)  # always reported
    return scale  # 1: original size; less: shrunk to fit

"""Layout tests for the PDF and picture translators.

They build small PDFs and pictures with the layouts that went wrong before (tables, lines
stored in pieces, headings between rules, crowded labels) and check the result. Azure is
never called: translation is replaced by a stand-in that returns longer text, as real
translations often are.

Run from the backend folder:  python -m pytest tests
"""
import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw

from app.services.pdf import pdf_inplace
from app.services.pictures import image_translator
from app.services.azure.ocr_types import TextLine


# ---------- helpers ----------

def _fake_translation(factor=1.4):
    """Every text becomes 'Zq' words, about `factor` times as long (no original word survives)."""
    def translate(texts, *args, **kwargs):
        out = []
        for text in texts:
            n = max(1, round(len(text) * factor / 5))
            out.append(" ".join("Zqzqz" for _ in range(n)))
        return out
    return translate


@pytest.fixture
def translated(monkeypatch):
    """translated(pdf_bytes, factor) -> (output pdf document, InPlaceResult)."""
    def run(pdf_bytes, factor=1.4):
        monkeypatch.setattr(pdf_inplace, "translate_texts", _fake_translation(factor))
        result = pdf_inplace.translate_pdf_in_place(pdf_bytes, "hi")
        return pymupdf.open(stream=result.content, filetype="pdf"), result
    return run


def _pdf(draw) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    draw(page)
    return doc.tobytes()


def _lines(page):
    """(rect, text) of every text line on the page."""
    found = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if text:
                found.append((pymupdf.Rect(line["bbox"]), text))
    return found


def _assert_no_overlap(lines):
    for i, (a, text_a) in enumerate(lines):
        for b, text_b in lines[i + 1:]:
            common = a & b
            if common.is_empty:
                continue
            smaller = min(a.get_area(), b.get_area()) or 1
            assert common.get_area() / smaller < 0.15, f"{text_a!r} overlaps {text_b!r}"


def _blocks(pdf_bytes):
    blocks, _, _ = pdf_inplace._read_blocks(pdf_bytes, {})
    return blocks


# ---------- reading ----------

def test_table_cells_are_read_one_by_one():
    rows, cols = 5, 3
    x, y, w, h = 60, 100, 150, 20

    def draw(page):
        for r in range(rows + 1):
            page.draw_line((x, y + r * h), (x + cols * w, y + r * h))
        for c in range(cols + 1):
            page.draw_line((x + c * w, y), (x + c * w, y + rows * h))
        for r in range(rows):
            for c in range(cols):
                page.insert_text((x + c * w + 4, y + r * h + 14), f"Cell row {r} col {c}", fontsize=10)

    blocks = _blocks(_pdf(draw))
    assert sorted(b.text for b in blocks) == sorted(f"Cell row {r} col {c}" for r in range(rows) for c in range(cols))
    assert all(b.cell is not None for b in blocks)


def test_a_line_stored_in_pieces_is_one_paragraph():
    def draw(page):
        page.insert_text((50, 100), "The first half of this sentence", fontsize=11)
        width = pymupdf.get_text_length("The first half of this sentence", fontsize=11)
        page.insert_text((50 + width + 9, 100), "continues in a second piece.", fontsize=11)

    assert [b.text for b in _blocks(_pdf(draw))] == ["The first half of this sentence continues in a second piece."]


def test_a_superscript_piece_stays_with_its_word():
    def draw(page):
        page.insert_text((50, 100), "Terminal bonus", fontsize=11)
        x = 50 + pymupdf.get_text_length("Terminal bonus", fontsize=11) + 1
        page.insert_text((x, 96), "3", fontsize=6.4)
        page.insert_text((x + 5, 100), ", if any", fontsize=11)

    texts = [b.text for b in _blocks(_pdf(draw))]
    assert len(texts) == 1 and texts[0].replace(" 3", "3") == "Terminal bonus3, if any"


def test_columns_far_apart_stay_apart():
    def draw(page):
        page.insert_text((50, 100), "Left column text", fontsize=11)
        page.insert_text((320, 100), "Right column text", fontsize=11)

    assert sorted(b.text for b in _blocks(_pdf(draw))) == ["Left column text", "Right column text"]


def _centred(page, y, text, size=12, font="tiro"):
    width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
    page.insert_text(((page.rect.width - width) / 2, y), text, fontsize=size, fontname=font)


def test_title_page_sentence_over_centred_lines_is_one_paragraph():
    lines = ["SUBMITTED TO THE SAVITRIBAI PHULE PUNE", "UNIVERSITY, PUNE IN THE PARTIAL FULFILMENT OF",
             "THE REQUIREMENTS", "FOR THE AWARD OF THE"]

    def draw(page):
        for i, text in enumerate(lines):
            _centred(page, 200 + i * 19, text)
        _centred(page, 200 + 3 * 19 + 30, "DEGREE OF")      # after a wider gap
        _centred(page, 320, "(Academic Year: 2025-26)")     # a bracketed aside: on its own
        _centred(page, 360, "SUBMITTED BY", font="tiit")    # italic: a new item
        for i in range(10):                                  # body text, so 12 is the body size
            page.insert_text((60, 500 + i * 14), "Body text of the page set in the same size.", fontsize=12)

    texts = [b.text for b in _blocks(_pdf(draw))]
    assert " ".join(lines) + " DEGREE OF" in texts
    assert "(Academic Year: 2025-26)" in texts and "SUBMITTED BY" in texts
    sentence = next(b for b in _blocks(_pdf(draw)) if b.text.startswith("SUBMITTED TO"))
    assert sentence.align == "center"


def test_stacked_headings_stay_apart():
    def draw(page):
        _centred(page, 100, "Assured Wealth Goal Platinum", size=14)
        _centred(page, 116, "Part A", size=14)
        _centred(page, 132, "FORWARDING LETTER", size=14)
        for i in range(10):
            page.insert_text((40, 200 + i * 13), "Body text of the letter in a smaller size, as usual.", fontsize=11)

    texts = [b.text for b in _blocks(_pdf(draw))]
    assert {"Assured Wealth Goal Platinum", "Part A", "FORWARDING LETTER"} <= set(texts)


def test_name_rows_laid_out_with_tabs_stay_rows():
    def draw(page):
        page.insert_text((200, 420), "Mr. Vedant Sudhakar Pawar         (Roll No.- 27)", fontsize=12)
        page.insert_text((200, 436), "Mr. Vinit Pravin Pawar", fontsize=12)
        page.insert_text((340, 436), "   ", fontsize=12)  # the typed tab, stored as spaces
        page.insert_text((378, 436), "(Roll No.- 28)", fontsize=12)

    texts = [b.text for b in _blocks(_pdf(draw))]
    assert texts == ["Mr. Vedant Sudhakar Pawar (Roll No.- 27)", "Mr. Vinit Pravin Pawar (Roll No.- 28)"]


def test_line_pushed_with_spaces_is_placed_by_its_letters():
    def draw(page):
        page.insert_text((60, 300), " " * 60 + "Prof. Vaishali Hiray", fontsize=12)

    block = _blocks(_pdf(draw))[0]
    assert block.rect.x0 > 60 + 100  # where the name starts, not the first space


def test_centred_title_page_lines_stay_centred(translated):
    def draw(page):
        for i, text in enumerate(["A Mini Project Report on", "SUBMITTED BY", "BE-B", "Under the guidance of"]):
            _centred(page, 150 + i * 40, text)

    doc, _ = translated(_pdf(draw), factor=0.8)  # a shorter translation shows where it is anchored
    middle = doc[0].rect.width / 2
    for rect, text in _lines(doc[0]):
        assert abs((rect.x0 + rect.x1) / 2 - middle) < 6, f"{text!r} is off centre"


# ---------- writing ----------

def test_table_translations_stay_in_their_cells(translated):
    rows, cols = 4, 3
    x, y, w, h = 60, 100, 150, 22

    def draw(page):
        for r in range(rows + 1):
            page.draw_line((x, y + r * h), (x + cols * w, y + r * h))
        for c in range(cols + 1):
            page.draw_line((x + c * w, y), (x + c * w, y + rows * h))
        for r in range(rows):
            for c in range(cols):
                page.insert_text((x + c * w + 4, y + r * h + 15), f"Item {r}{c}", fontsize=10)

    doc, _ = translated(_pdf(draw), factor=1.8)
    lines = _lines(doc[0])
    assert lines
    for rect, _text in lines:  # a translation may wrap, but only inside its own cell
        middle = pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
        cell = pymupdf.Rect(x + int((middle.x - x) // w) * w, y + int((middle.y - y) // h) * h, 0, 0)
        cell.x1, cell.y1 = cell.x0 + w, cell.y0 + h
        assert (cell + (-1, -1, 1, 1)).contains(rect), "translation runs out of its cell"


def test_no_original_text_is_left(translated):
    def draw(page):
        page.insert_text((50, 100), "Original heading", fontsize=16)
        page.insert_text((50, 130), "An original paragraph line", fontsize=11)
        page.insert_text((50, 160), "Policy", fontsize=11)
        x = 50 + pymupdf.get_text_length("Policy", fontsize=11) + 1
        page.insert_text((x, 156), "1", fontsize=6.4)

    doc, _ = translated(_pdf(draw))
    text = doc[0].get_text()
    for word in ("Original", "original", "paragraph", "Policy"):
        assert word not in text


def test_heading_between_rules_stays_on_one_line(translated):
    def draw(page):
        page.draw_line((30, 105), (240, 105))
        page.draw_line((360, 105), (565, 105))
        width = pymupdf.get_text_length("Short", fontsize=14)
        page.insert_text((300 - width / 2, 110), "Short", fontsize=14)  # centred between the rules

    doc, _ = translated(_pdf(draw), factor=3)
    lines = _lines(doc[0])
    assert len(lines) == 1, "the heading wrapped onto more lines"
    assert lines[0][0].x0 > 235 and lines[0][0].x1 < 365, "the heading ran over the rules"


def test_short_line_uses_space_beside_it(translated):
    def draw(page):
        page.insert_text((50, 100), "Ends here.", fontsize=11)
        page.insert_text((50, 125), "Next paragraph starts right below.", fontsize=11)

    doc, _ = translated(_pdf(draw), factor=2.5)
    lines = _lines(doc[0])
    first = [rect for rect, _ in lines if rect.y0 < 105]
    assert len(first) == 1, "the short line wrapped instead of using the free space beside it"
    _assert_no_overlap(lines)


def test_crowded_page_never_overlaps(translated):
    def draw(page):
        for row in range(12):
            for col in range(4):
                page.insert_text((40 + col * 135, 80 + row * 22), f"Label {row} {col}", fontsize=9)
        page.insert_text((40, 360), "A long paragraph that will grow a lot once it is translated", fontsize=11)
        page.insert_text((40, 374), "and its second line, closely followed by more text.", fontsize=11)
        page.insert_text((40, 390), "Following line", fontsize=11)

    doc, _ = translated(_pdf(draw), factor=2.5)
    _assert_no_overlap(_lines(doc[0]))


def test_much_longer_translation_is_reported(translated):
    def draw(page):
        page.draw_rect(pymupdf.Rect(48, 88, 120, 104))
        page.insert_text((52, 100), "Tiny box", fontsize=10)

    _, result = translated(_pdf(draw), factor=8)
    assert result.cramped >= 1


# ---------- two-column pages (papers, newsletters) ----------

_PAPER = ("In the era of digital transformation the demand for intelligent human-like conversational systems "
          "has grown rapidly across industries Traditional chatbots which rely heavily on predefined rule-based "
          "responses often fail to understand the context tone and intent behind user inputs resulting in rigid "
          "unsatisfactory interactions with their users").split() * 2


def _justified_column(page, x, width, size, font, rows):
    """A justified column, each word stored as its own piece (as many PDF makers do)."""
    lines, current = [], []
    for word in _PAPER:
        if current and pymupdf.get_text_length(" ".join(current + [word]), fontname=font, fontsize=size) > width:
            lines.append(current)
            current = []
        current.append(word)
    for i, words in enumerate(lines[:rows]):
        widths = [pymupdf.get_text_length(w, fontname=font, fontsize=size) for w in words]
        gap = (width - sum(widths)) / max(1, len(words) - 1)
        left = x
        for word, w in zip(words, widths):
            page.insert_text((left, 100 + i * size * 1.2), word, fontsize=size, fontname=font)
            left += w + gap


@pytest.mark.parametrize("gutter", [10, 13, 18])
def test_narrow_gutter_keeps_columns_apart(gutter):
    # a 9 pt bold abstract beside 10 pt body text, a gutter narrower than the gap allowed inside a line:
    # the two columns were once read as one line and their translations written over each other
    width = (612 - 108 - gutter) / 2

    def draw(page):
        _justified_column(page, 54, width, 9, "tibo", 12)
        _justified_column(page, 54 + width + gutter, width, 10, "tiro", 12)

    blocks = _blocks(_pdf(draw))
    assert len(blocks) == 2
    assert all(b.rect.width <= width + 2 for b in blocks), "a paragraph runs across both columns"


def test_two_columns_translated_never_overlap(translated):
    width = (612 - 108 - 12) / 2

    def draw(page):
        _justified_column(page, 54, width, 9, "tibo", 12)
        _justified_column(page, 54 + width + 12, width, 10, "tiro", 12)

    doc, _ = translated(_pdf(draw), factor=1.6)
    gutter = 54 + width + 6
    crossing = [text for rect, text in _lines(doc[0]) if rect.x0 < gutter - 2 and rect.x1 > gutter + 2]
    assert not crossing, f"translated text runs across the gutter: {crossing[:2]}"


def test_aligned_word_gaps_of_one_column_do_not_split_it():
    # a column whose lines were all cut at the same place, a wide word space apart: one paragraph
    def draw(page):
        cut = 50 + pymupdf.get_text_length("Alpha beta", fontsize=10) + 5
        for row in range(8):
            page.insert_text((50, 100 + row * 13), "Alpha beta", fontsize=10)
            page.insert_text((cut, 100 + row * 13), "gamma delta epsilon", fontsize=10)

    blocks = _blocks(_pdf(draw))
    assert len(blocks) == 1


# ---------- text standing on end ----------

def test_turned_labels_are_translated_the_same_way_round(translated):
    def draw(page):
        page.insert_text((50, 100), "Ordinary text across the page", fontsize=11)
        page.insert_text((80, 400), "Column heading upwards", fontsize=10, rotate=90)
        page.insert_text((300, 200), "Side label downwards", fontsize=10, rotate=270)
        # a diagonal watermark is left as it is
        page.insert_text((200, 700), "DRAFT COPY", fontsize=30, morph=(pymupdf.Point(200, 700), pymupdf.Matrix(45)))

    doc, _ = translated(_pdf(draw))
    page = doc[0]
    text = page.get_text()
    for word in ("Ordinary", "Column", "heading", "Side", "label"):
        assert word not in text, f"{word!r} was left untranslated"
    assert "DRAFT" in text
    directions = {tuple(round(v) for v in line["dir"])
                  for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
                  if "Zqzqz" in "".join(span["text"] for span in line["spans"])}
    assert {(1, 0), (0, -1), (0, 1)} <= directions, f"translations not written the same way round: {directions}"


# ---------- last-resort safeguards ----------

def _block(rect, text="Text"):
    return pdf_inplace._Block(page=0, rect=pymupdf.Rect(rect), spans=[pymupdf.Rect(rect)], text=text, size=10,
                              color=(0, 0, 0), bold=False, italic=False, serif=False, align="left",
                              line_height=1.2, lines=3)


def test_blocks_misread_on_top_of_each_other_are_still_written_apart():
    # however a page is misread, no two translations are ever written over each other
    for rects in (
        [(50, 100, 550, 160), (300, 120, 550, 200)],   # overlapping
        [(54, 90, 558, 211), (312, 114, 558, 187)],    # one wholly inside the other (columns read as one)
    ):
        blocks = [_block(rect) for rect in rects]
        boxes = pdf_inplace._separate(blocks, [pymupdf.Rect(b.rect) for b in blocks])
        common = boxes[0] & boxes[1]
        assert common.is_empty or common.width < 0.5 or common.height < 0.5, rects


def test_a_passage_that_cannot_fit_is_still_written_and_reported():
    doc = pymupdf.open()
    page = doc.new_page()
    block = _block((50, 100, 52, 101), "Zqzqz " * 200)
    scale = pdf_inplace._insert(page, pymupdf.Rect(50, 100, 52, 101), block.text, block)
    assert "Zqzqz" in page.get_text(), "the passage was left out"
    assert scale < pdf_inplace.CRAMPED_SCALE, "the user was not told"


# ---------- pictures ----------

def test_picture_table_borders_survive():
    width, height, rows, cols = 600, 200, 4, 3
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    cw, ch = (width - 20) // cols, (height - 20) // rows
    for r in range(rows + 1):
        draw.line([(10, 10 + r * ch), (10 + cols * cw, 10 + r * ch)], fill="black", width=2)
    for c in range(cols + 1):
        draw.line([(10 + c * cw, 10), (10 + c * cw, 10 + rows * ch)], fill="black", width=2)
    lines = []
    for r in range(rows):
        for c in range(cols):
            # OCR boxes that touch the borders, as tight tables give
            box = (10 + c * cw + 1, 10 + r * ch + 2, 10 + (c + 1) * cw - 1, 10 + (r + 1) * ch - 2)
            draw.rectangle([box[0] + 20, box[1] + 10, box[2] - 20, box[3] - 10], fill="gray")
            lines.append(TextLine(f"text {r}{c}", box))
    before = np.asarray(image).copy()

    result = np.asarray(image_translator._draw_translations(image, lines, ["Zqzqz zq"] * len(lines)))

    border = np.zeros(before.shape[:2], dtype=bool)
    for r in range(rows + 1):
        border[10 + r * ch, 10:10 + cols * cw] = True
    for c in range(cols + 1):
        border[10:10 + rows * ch, 10 + c * cw] = True
    assert (result[border] == before[border]).all(), "a table border was painted over"


# ---------- keep_as_is.txt (logos, taglines) ----------

@pytest.fixture
def logo_entries(monkeypatch):
    """keep_as_is.txt replaced by the Bajaj Life logo's lines, whatever the real file holds."""
    from app.services.text import keep_as_is
    entries = frozenset(keep_as_is._key(t) for t in ("BAJAJ", "LIFE", "LIFE GOALS. DONE."))
    monkeypatch.setattr(keep_as_is, "entries", lambda: entries)


def test_keep_as_is_matching(logo_entries):
    from app.services.text.keep_as_is import keep
    assert keep("LIFE GOALS. DONE.") and keep("LIFE GOALS.DONE") and keep(" BAJAJ ")
    assert not keep("Life")                      # an ordinary heading is still translated
    assert not keep("LIFE GOALS. DONE. And more")  # only whole lines


def test_pdf_logo_text_stays_untouched(translated, logo_entries):
    def draw(page):
        page.insert_text((460, 40), "BAJAJ", fontsize=9, fontname="Courier-Bold")
        page.insert_text((510, 34), "LIFE", fontsize=14, fontname="Courier-Bold")
        page.insert_text((460, 55), "LIFE GOALS. DONE.", fontsize=8, fontname="Courier-Bold")
        page.insert_text((50, 120), "Life is translated here", fontsize=11)

    source = _pdf(draw)
    before = {text: rect for rect, text in _lines(pymupdf.open(stream=source, filetype="pdf")[0])}
    doc, _ = translated(source)
    after = {text: rect for rect, text in _lines(doc[0])}
    for text in ("BAJAJ", "LIFE", "LIFE GOALS. DONE."):
        assert text in after and after[text] == before[text], f"{text!r} was changed or moved"
    assert "Life is translated here" not in after
    fonts = {span["font"] for block in doc[0].get_text("dict")["blocks"] for line in block.get("lines", [])
             for span in line["spans"] if span["text"].strip() in ("BAJAJ", "LIFE")}
    assert all("Courier" in font for font in fonts), "the logo was redrawn in another font"


def test_picture_logo_is_not_covered(monkeypatch, logo_entries):
    image = Image.new("RGB", (300, 120), (0, 90, 170))
    draw = ImageDraw.Draw(image)
    draw.rectangle([20, 20, 120, 50], fill="white")   # stands in for the logo's lettering
    draw.rectangle([20, 80, 200, 100], fill="white")  # an ordinary line of text
    lines = [TextLine("LIFE GOALS. DONE.", (20, 20, 120, 50)), TextLine("Some other text", (20, 80, 200, 100))]
    monkeypatch.setattr(image_translator, "read_text_lines", lambda _bytes: lines)
    monkeypatch.setattr(image_translator, "translate_texts", lambda texts, *a, **k: ["Zqzqz"] * len(texts))
    before = np.asarray(image).copy()

    result, characters = image_translator.translate_picture(image, "hi")
    after = np.asarray(result)
    assert (after[18:53, 18:123] == before[18:53, 18:123]).all(), "the logo was painted over"
    assert characters == len("Some other text")

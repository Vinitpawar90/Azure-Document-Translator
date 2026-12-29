"""Checks how a PDF would come out of the in-place translator, without calling Azure.

Every passage is "translated" into stand-in words about `growth` times as long (real
translations into Hindi or Marathi are often 30-60% longer), the PDF is laid out exactly
as a real translation would be, and the result is checked for the faults users have met:

- overlap:   two translations written over each other (columns read as one line, ...)
- missing:   a passage that was not written at all
- leftover:  original words still on the page (text that was not removed or not translated)
- lost:      a number of the original that is on neither the page nor in a translated passage
- cramped:   passages set much smaller than the original to fit (not a fault, but worth a look)

Used by scripts/check_pdf.py (one file, by hand) and tests/test_samples.py (every PDF in
tests/samples, on each test run). Scanned pages go through OCR, not this layout, and are skipped.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pymupdf

from app.services.pdf import pdf_inplace
from app.services.pdf.pdf_converter import prepare_pdf, scanned_pages

STAND_IN = "Zqzqz"
_NUMBER = re.compile(r"\d[\d,.]*\d|\d")
_WORD = re.compile(r"[^\W\d_]{4,}")  # words of 4+ letters: short ones (a, of, the) are not telling


@dataclass
class Problem:
    page: int        # 1-based, as people count pages
    kind: str        # overlap | missing | leftover | lost
    detail: str
    rect: Optional[pymupdf.Rect] = None


@dataclass
class Report:
    pages: int
    scanned: List[int]
    passages: int = 0
    cramped: int = 0
    problems: List[Problem] = field(default_factory=list)
    content: bytes = b""  # the stand-in translation, problems outlined in red

    @property
    def ok(self) -> bool:
        return not self.problems


def _stand_in(growth: float):
    def translate(texts, *args, **kwargs):
        return [" ".join(STAND_IN for _ in range(max(1, round(len(t) * growth / 6)))) for t in texts]
    return translate


def check_pdf(pdf_bytes: bytes, growth: float = 1.5) -> Report:
    prepared = prepare_pdf(pdf_bytes)
    scanned = scanned_pages(prepared)
    with pymupdf.open(stream=prepared, filetype="pdf") as doc:
        total = doc.page_count
    report = Report(pages=total, scanned=[n + 1 for n in scanned])

    written: Dict[int, List[Tuple[pymupdf.Rect, str]]] = {}
    real_insert, real_translate = pdf_inplace._insert, pdf_inplace.translate_texts

    def recording_insert(page, box, text, block):
        scale = real_insert(page, box, text, block)
        written.setdefault(page.number, []).append((pymupdf.Rect(box), block.text))
        if scale <= 0:
            report.problems.append(Problem(page.number + 1, "missing",
                                           f"not written: {block.text[:60]!r}", pymupdf.Rect(box)))
        return scale

    pdf_inplace._insert, pdf_inplace.translate_texts = recording_insert, _stand_in(growth)
    try:
        blocks, _, _ = pdf_inplace._read_blocks(prepared, {})
        result = pdf_inplace.translate_pdf_in_place(prepared, "hi")
    finally:
        pdf_inplace._insert, pdf_inplace.translate_texts = real_insert, real_translate
    report.passages = sum(len(boxes) for boxes in written.values())
    report.cramped = result.cramped

    # overlap: boxes of two different passages on one page
    for number, boxes in written.items():
        for i, (a, text_a) in enumerate(boxes):
            for b, text_b in boxes[i + 1:]:
                common = a & b
                if not common.is_empty and common.width > 1 and common.height > 1:
                    report.problems.append(Problem(number + 1, "overlap",
                                                   f"{text_a[:40]!r} overlaps {text_b[:40]!r}", common))

    # leftover: words of the passages sent for translation still on the page
    sent: Dict[int, set] = {}
    for block in blocks:
        sent.setdefault(block.page, set()).update(_WORD.findall(block.text))
    out = pymupdf.open(stream=result.content, filetype="pdf")
    try:
        for page in out:
            if page.number in scanned:
                continue
            words = sent.get(page.number, set())
            for word in page.get_text("words"):
                if word[4] != STAND_IN and word[4].strip(".,;:()[]") in words:
                    report.problems.append(Problem(page.number + 1, "leftover",
                                                   f"original word still there: {word[4]!r}",
                                                   pymupdf.Rect(word[:4])))
        with pymupdf.open(stream=prepared, filetype="pdf") as original:
            for page in original:
                if page.number in scanned:
                    continue
                translated = " ".join(block.text for block in blocks if block.page == page.number)
                kept = out[page.number].get_text() + translated
                for number in sorted(set(_NUMBER.findall(page.get_text())) - set(_NUMBER.findall(kept))):
                    if number not in translated:
                        report.problems.append(Problem(page.number + 1, "lost", f"number gone: {number!r}"))
        for problem in report.problems:
            if problem.rect is not None:
                out[problem.page - 1].draw_rect(problem.rect + (-1, -1, 1, 1), color=(1, 0, 0), width=1.2)
        report.content = out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()
    return report

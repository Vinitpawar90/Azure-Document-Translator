"""Text in every corner of a file gets translated, and what is left is measured.

- pictures inside Word / PowerPoint / Excel files and PDFs (embedded_pictures)
- English left in Excel, text and web-page translations (leftover_english)
- the check of every finished file (quality_check)
- names and lines kept as they are, changeable while the app runs (term_store)

Azure is never called: OCR + translation of a picture is replaced by a stand-in that paints
a red box (as if the translation were drawn) and reports some characters.
"""
import io
import zipfile

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw

from app.routes.translate_routes import Outcome
from app.services.pictures import embedded_pictures
from app.services.text import glossary, keep_as_is, leftover_english as le, quality_check, term_store

# ---------- helpers ----------

def _picture(size=(300, 120), text="Hello diagram", alpha=False):
    mode, background = ("RGBA", (0, 0, 0, 0)) if alpha else ("RGB", (255, 255, 255))
    image = Image.new(mode, size, background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, size[0] - 10, size[1] - 10), fill=(200, 230, 255, 255) if alpha else (200, 230, 255))
    draw.text((30, size[1] // 2), text, fill=(0, 0, 0))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def fake_ocr(monkeypatch):
    """Pictures 'translated' by painting a red box; calls are counted."""
    calls = []

    def translate_picture(image, target_language, source_language=None, ocr_bytes=None):
        calls.append(image.size)
        result = image.copy()
        ImageDraw.Draw(result).rectangle((20, 20, 80, 60), fill=(255, 0, 0))
        return result, 12

    monkeypatch.setattr(embedded_pictures, "translate_picture", translate_picture)
    monkeypatch.setattr(embedded_pictures.ocr, "is_configured", lambda: True)
    return calls


def _zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


def _read(content, name):
    return zipfile.ZipFile(io.BytesIO(content)).read(name)


# ---------- pictures in Office files ----------

def test_word_picture_text_is_translated_and_icons_are_left(fake_ocr):
    content = _zip({
        "word/document.xml": "<w:document/>",
        "word/media/image1.png": _picture(),
        "word/media/icon.png": _picture(size=(24, 24)),  # an icon: too small to hold text
    })
    result = embedded_pictures.translate_office_pictures(content, ".docx", "mr")
    assert (result.translated, result.ocr_calls, result.skipped) == (1, 1, 0)
    picture = Image.open(io.BytesIO(_read(result.content, "word/media/image1.png"))).convert("RGB")
    assert picture.getpixel((50, 40)) == (255, 0, 0), "the translated picture was not put back"
    assert _read(result.content, "word/media/icon.png") == _read(content, "word/media/icon.png")


def test_transparent_picture_stays_transparent(fake_ocr):
    content = _zip({"ppt/media/image1.png": _picture(alpha=True)})
    result = embedded_pictures.translate_office_pictures(content, ".pptx", "hi")
    picture = Image.open(io.BytesIO(_read(result.content, "ppt/media/image1.png")))
    assert picture.mode == "RGBA"
    assert picture.getpixel((2, 2))[3] == 0, "the transparent corner became opaque"
    assert picture.getpixel((50, 40)) == (255, 0, 0, 255), "the drawn translation is not visible"


def test_pictures_without_text_are_left_as_they_are(monkeypatch):
    monkeypatch.setattr(embedded_pictures, "translate_picture", lambda image, *a, **k: (image, 0))
    monkeypatch.setattr(embedded_pictures.ocr, "is_configured", lambda: True)
    content = _zip({"xl/media/image1.png": _picture()})
    result = embedded_pictures.translate_office_pictures(content, ".xlsx", "hi")
    assert result.content == content and result.translated == 0 and result.ocr_calls == 1


def test_without_ocr_pictures_are_counted_as_skipped(monkeypatch):
    monkeypatch.setattr(embedded_pictures.ocr, "is_configured", lambda: False)
    content = _zip({"word/media/image1.png": _picture()})
    result = embedded_pictures.translate_office_pictures(content, ".docx", "hi")
    assert result.content == content and result.skipped == 1


def test_a_failing_picture_never_fails_the_translation(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("OCR down")
    monkeypatch.setattr(embedded_pictures, "translate_picture", broken)
    monkeypatch.setattr(embedded_pictures.ocr, "is_configured", lambda: True)
    content = _zip({"word/media/image1.png": _picture()})
    result = embedded_pictures.translate_office_pictures(content, ".docx", "hi")
    assert result.content == content and result.translated == 0


# ---------- pictures in PDFs ----------

def test_pdf_picture_shown_on_two_pages_is_translated_once(fake_ocr):
    doc = pymupdf.open()
    for _ in range(2):
        page = doc.new_page()
        page.insert_text((72, 72), "Some text", fontsize=11)
        page.insert_image(pymupdf.Rect(100, 100, 400, 220), stream=_picture(alpha=True))
        page.insert_image(pymupdf.Rect(100, 300, 112, 312), stream=_picture(size=(24, 24)))  # a bullet icon
    result = embedded_pictures.translate_pdf_pictures(doc.tobytes(), "mr")
    assert (result.translated, result.ocr_calls) == (1, 1) and len(fake_ocr) == 1
    out = pymupdf.open(stream=result.content, filetype="pdf")
    for page in out:
        pix = page.get_pixmap(dpi=72, clip=pymupdf.Rect(100, 100, 400, 220))
        assert pix.pixel(50, 40) == (255, 0, 0), f"page {page.number + 1} still shows the old picture"
        assert pix.pixel(2, 2) == (255, 255, 255), "transparency lost"


# ---------- English left in other formats ----------

def _stand_in(sent):
    def translate(pieces):
        sent.extend(pieces)
        return [f"[मराठी:{len(p)}]" for p in pieces]
    return translate


def test_excel_cells_left_in_english_are_translated():
    shared = ('<sst><si><t>ग्राहक सेवा अहवाल</t></si><si><t>Customer Satisfaction Score</t></si>'
              '<si><r><t>मासिक </t></r><r><t>Average Handling Time</t></r></si></sst>')
    content = _zip({"xl/sharedStrings.xml": shared, "xl/worksheets/sheet1.xml": "<worksheet/>"})
    sent = []
    out = le.finish_office_file(content, ".xlsx", _stand_in(sent))
    assert sorted(sent) == ["Average Handling Time", "Customer Satisfaction Score"]
    assert "Customer" not in _read(out, "xl/sharedStrings.xml").decode()


def test_excel_as_azure_writes_it_is_read():
    # Azure's translated workbooks use prefixed tags and inline strings (x:is / x:t), not Excel's own <t>
    sheet = ('<x:worksheet xmlns:x="m"><x:sheetData><x:row r="1">'
             '<x:c r="A1" t="inlineStr"><x:is><x:t>ग्राहक समाधान गुणांकन</x:t></x:is></x:c>'
             '<x:c r="A2" t="inlineStr"><x:is><x:t>Net Promoter Score</x:t></x:is></x:c>'
             '</x:row></x:sheetData></x:worksheet>')
    content = _zip({"xl/worksheets/sheet1.xml": sheet})
    assert le.office_texts(content, ".xlsx") == ["ग्राहक समाधान गुणांकन", "Net Promoter Score"]
    sent = []
    out = le.finish_office_file(content, ".xlsx", _stand_in(sent))
    assert sent == ["Net Promoter Score"] and "<x:t>[मराठी:18]</x:t>" in _read(out, "xl/worksheets/sheet1.xml").decode()


def test_powerpoint_master_and_layout_text_is_reached():
    # a footer on the slide master shows on every slide
    slide = '<p:sld><a:p><a:r><a:t>ग्राहक सेवा</a:t></a:r></a:p></p:sld>'
    master = '<p:sldMaster><a:p><a:r><a:t>Confidential</a:t></a:r></a:p></p:sldMaster>'
    content = _zip({"ppt/slides/slide1.xml": slide, "ppt/slideMasters/slideMaster1.xml": master})
    sent = []
    le.finish_office_file(content, ".pptx", _stand_in(sent), "mr")
    assert sent == ["Confidential"]


def test_smartart_and_chart_text_in_word_is_reached():
    document = '<w:document><w:p><w:r><w:t>हा अहवाल ग्राहक सेवेबद्दल आहे.</w:t></w:r></w:p></w:document>'
    diagram = '<dgm:dataModel><a:p><a:r><a:t>Collect Feedback</a:t></a:r></a:p></dgm:dataModel>'
    content = _zip({"word/document.xml": document, "word/diagrams/data1.xml": diagram})
    sent = []
    le.finish_office_file(content, ".docx", _stand_in(sent))
    assert sent == ["Collect Feedback"]


def test_text_file_and_web_page_left_english_is_translated():
    sent = []
    text = "हा अहवाल\n\"Customer Service Report\" पहा.\n".encode("utf-8")
    out = le.finish_text_file(text, ".txt", _stand_in(sent)).decode("utf-8")
    assert sent == ["Customer Service Report"] and "Customer" not in out and out.endswith("\n")

    sent.clear()
    page = ('<html><head><style>.Customer { color: red }</style></head>'
            '<body><p class="Customer">ग्राहक सेवा: Customer Service &amp; Support</p></body></html>').encode()
    out = le.finish_text_file(page, ".html", _stand_in(sent)).decode("utf-8")
    assert sent == ["Customer Service & Support"]
    assert '<p class="Customer">' in out and ".Customer { color: red }" in out  # markup untouched


# ---------- the check of every finished file ----------

def test_check_measures_english_left_in_a_marathi_pdf():
    doc = pymupdf.open()
    page = doc.new_page()
    # Devanagari needs a font that has it; the check reads the text, it does not look at it
    page.insert_htmlbox(pymupdf.Rect(50, 50, 550, 300),
                        'हा अभ्यास "Engineering Chatbots" या शीर्षकाने सादर केला गेला. '
                        'त्यात LSTM आणि NLP वापरले. संपूर्ण अहवाल मराठीत आहे आणि वाचण्यास सोपा आहे.')
    result = quality_check.check(doc.tobytes(), ".pdf", "mr")
    assert result.checked and result.words > 10
    assert result.phrases == {"Engineering Chatbots": 1, "LSTM": 1, "NLP": 1}
    assert result.leftover_words == 4


def test_check_measures_hindi_left_in_an_english_file():
    text = "This report covers customer service.\nकृपया ध्यान दें\nThe rest is in English.".encode("utf-8")
    result = quality_check.check(text, ".txt")
    assert result.phrases == {"कृपया ध्यान दें": 1}


def test_check_notice_only_when_noticeable():
    small = quality_check.QualityResult(checked=True, words=1000, leftover_words=3, phrases={"ELIZA": 3})
    large = quality_check.QualityResult(checked=True, words=200, leftover_words=20,
                                        phrases={"Engineering Chatbots": 5, "Deep Neural Networks": 2})
    assert small.notice() == ""
    assert "20 words" in large.notice() and "Engineering Chatbots" in large.notice()


def test_check_never_fails():
    assert quality_check.check(b"not a pdf", ".pdf").checked is False
    assert quality_check.check(b"\x89PNG", ".png").checked is False


def test_notices_tell_about_pictures():
    outcome = Outcome(b"", ".docx", "x", 0, 1)
    outcome.add_pictures(embedded_pictures.PictureResult(b"new", translated=2, characters=30, ocr_calls=3,
                                                         skipped=1), " (not set up)")
    assert outcome.content == b"new" and outcome.ocr_calls == 3 and outcome.text_characters == 30
    notices = outcome.notices()
    assert "2 picture(s)" in notices and "1 picture(s) in this file may contain text" in notices


# ---------- terms changeable while the app runs ----------

def test_names_and_lines_from_the_database_are_used(monkeypatch):
    stored = {"name": ("Talk ChatBot",), "line": ("LIFE GOALS. DONE.",)}
    monkeypatch.setattr(term_store, "database_terms", lambda kind: stored[kind])
    assert "Talk ChatBot" in glossary.terms()
    assert glossary.has_terms("the AI-based Talk ChatBot answers")
    assert keep_as_is.keep("LIFE GOALS. DONE.")
    stored["name"] = ()  # removed in the database: gone at once, no restart
    assert not glossary.has_terms("the AI-based Talk ChatBot answers")


def test_text_files_are_read_again_when_they_change(tmp_path, monkeypatch):
    monkeypatch.setattr(term_store, "REFRESH_SECONDS", 0)
    path = tmp_path / "glossary.txt"
    path.write_text("# names\nAcme Corp\n", encoding="utf-8")
    assert term_store.file_lines(path) == ("Acme Corp",)
    path.write_text("Acme Corp\nGlobex\n", encoding="utf-8")
    import os
    os.utime(path, (path.stat().st_atime, path.stat().st_mtime + 5))
    assert term_store.file_lines(path) == ("Acme Corp", "Globex")


def test_database_terms_are_not_read_before_the_app_starts_them():
    assert term_store.database_terms("name") == () or term_store._enabled

"""Faults found in review: each one lost content, broke a file, or hid a failure from the user.

Azure is never called: requests are answered by stand-ins, and the database is replaced.
"""
import asyncio
import io
import zipfile
from xml.dom import minidom

import pymupdf
import pytest
import requests
from fastapi import HTTPException
from PIL import Image, ImageDraw

from app.routes import translate_routes as routes
from app.services import errors, job, limits
from app.services.azure import azure_http, azure_text_translator, ocr
from app.services.pdf import layout_check, pdf_converter, pdf_inplace, scanned_pdf
from app.services.pictures import embedded_pictures, image_translator
from app.services.records import file_store, history_service, usage_service
from app.services.text import glossary, leftover_english as le, quality_check, text_repair
from app.utils import file_validator
from app.utils.body_limit import BodyLimit


def _stand_in(texts, *args, **kwargs):
    return [" ".join("Zqzqz" for _ in range(max(1, len(t) // 5))) for t in texts]


@pytest.fixture(autouse=True)
def no_azure(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to reach Azure")
    monkeypatch.setattr(requests, "request", refuse)
    monkeypatch.setattr(pdf_inplace, "translate_texts", _stand_in)
    monkeypatch.setattr(ocr, "is_configured", lambda: False)


def _open(content):
    return pymupdf.open(stream=content, filetype="pdf")


# ---------- PDF ----------

def _turned(rotation, crop=False):
    """A page that reads upright, stored turned."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    if crop:
        page.set_cropbox(pymupdf.Rect(20, 30, 575, 800))
    page.set_rotation(rotation)
    for i in range(8):
        page.insert_text(pymupdf.Point(60, 80 + i * 50) * page.derotation_matrix,
                         f"Landscape line {i} about the policy benefits", fontsize=12, rotate=rotation)
    return doc.tobytes()


@pytest.mark.parametrize("crop", [False, True])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_turned_pages_are_translated_not_emptied(rotation, crop):
    source = _turned(rotation, crop)
    prepared = pdf_converter.prepare_pdf(source)
    before, after = _open(source)[0], _open(prepared)[0]
    assert after.rotation == 0 and after.rect.width == pytest.approx(before.rect.width)
    a, b = before.get_pixmap(dpi=50), after.get_pixmap(dpi=50)
    assert (a.width, a.height) == (b.width, b.height)
    changed = sum(abs(x - y) > 60 for x, y in zip(a.samples, b.samples)) / len(a.samples)
    assert changed < 0.02, "turning the page upright changed how it looks"

    page = _open(pdf_inplace.translate_pdf_in_place(prepared, "hi").content)[0]
    assert "Landscape" not in page.get_text()
    words = page.get_text("words")
    line = "Landscape line 0 about the policy benefits"
    assert len(words) == 8 * len(_stand_in([line])[0].split()), "a passage is missing"
    assert all(page.rect.contains(pymupdf.Rect(word[:4])) for word in words), "text off the page"


def _row_stored_as_one_line():
    doc = pymupdf.open()
    page = doc.new_page()
    for x in (72, 250, 400):
        page.draw_line((x, 100), (x, 190))
    for y in (100, 130, 160, 190):
        page.draw_line((72, y), (400, y))
    space = pymupdf.get_text_length(" ", fontsize=11)
    for i, (label, number) in enumerate([("Annual premium", "12,500"), ("Sum assured", "10,00,000"), ("Term", "20")]):
        spaces = int((185 - pymupdf.get_text_length(label, fontsize=11)) / space)
        page.insert_text((80, 120 + i * 30), label + " " * spaces + number, fontsize=11)
    return doc.tobytes()


def test_numbers_in_a_table_row_stored_as_one_line_stay():
    text = _open(pdf_inplace.translate_pdf_in_place(_row_stored_as_one_line(), "hi").content)[0].get_text()
    assert all(number in text for number in ("12,500", "10,00,000", "20"))
    assert "premium" not in text and "Zqzqz" in text


def test_layout_check_reports_a_lost_number(monkeypatch):
    source = _row_stored_as_one_line()
    assert layout_check.check_pdf(source).ok
    remove = pdf_inplace._remove_text

    def remove_too_much(page, blocks):
        remove(page, blocks)
        page.add_redact_annot(pymupdf.Rect(251, 100, 399, 130))
        page.apply_redactions(graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    monkeypatch.setattr(pdf_inplace, "_remove_text", remove_too_much)
    assert "lost" in {problem.kind for problem in layout_check.check_pdf(source).problems}


def _photo():
    out = io.BytesIO()
    Image.effect_noise((200, 300), 80).convert("RGB").save(out, "PNG")
    return out.getvalue()


def test_a_photo_page_does_not_fail_a_text_pdf(monkeypatch):
    monkeypatch.setattr(ocr, "is_configured", lambda: True)
    monkeypatch.setattr(scanned_pdf, "translate_picture", lambda image, *a, **k: (image, 0))
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=_photo())
    doc.new_page().insert_text((72, 72), "Normal text page about benefits")
    outcome = asyncio.run(routes._translate_pdf(doc.tobytes(), "hi", None))
    out = _open(outcome.content)
    assert out.page_count == 2 and out[0].get_images() and "Zqzqz" in out[1].get_text()
    assert outcome.notices() == ""


def _scan(pages):
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_image(page.rect, stream=_photo())
    return doc.tobytes()


def test_one_failed_scanned_page_keeps_the_others(monkeypatch):
    monkeypatch.setattr(ocr, "is_configured", lambda: True)
    calls = []

    def translate(image, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise errors.ServiceError("busy", 429)
        return image, 10
    monkeypatch.setattr(scanned_pdf, "translate_picture", translate)
    outcome = asyncio.run(routes._translate_pdf(_scan(3), "hi", None))
    assert _open(outcome.content).page_count == 3 and outcome.failed_pages == 1
    assert "1 scanned page(s) could not be read" in outcome.notices()


def test_a_scan_that_fails_completely_is_an_error(monkeypatch):
    monkeypatch.setattr(ocr, "is_configured", lambda: True)

    def translate(*args, **kwargs):
        raise errors.ServiceError("denied", 401)
    monkeypatch.setattr(scanned_pdf, "translate_picture", translate)
    with pytest.raises(errors.ServiceError, match="denied"):
        asyncio.run(routes._translate_pdf(_scan(2), "hi", None))


def test_a_pdf_without_readable_text_says_so():
    doc = pymupdf.open()
    doc.new_page().draw_rect((50, 50, 200, 200))
    assert "No readable text" in asyncio.run(routes._translate_pdf(doc.tobytes(), "hi", None)).notices()


# ---------- pictures ----------

def test_every_page_of_a_tiff_is_translated(monkeypatch):
    def translate(image, *args, **kwargs):
        result = image.copy()
        ImageDraw.Draw(result).rectangle((0, 0, 20, 20), fill=(1, 2, 3))
        return result, 5
    monkeypatch.setattr(image_translator, "translate_picture", translate)
    frames = [Image.new("RGB", (200, 200), color) for color in ("white", "red", "blue")]
    source = io.BytesIO()
    frames[0].save(source, "TIFF", save_all=True, append_images=frames[1:], dpi=(300, 300))
    content, characters, pages = image_translator.translate_image(source.getvalue(), ".tiff", "hi")
    out = Image.open(io.BytesIO(content))
    assert (out.n_frames, characters, pages) == (3, 15, 3)
    for number, color in enumerate([(255, 255, 255), (255, 0, 0), (0, 0, 255)]):
        out.seek(number)
        assert out.getpixel((100, 100)) == color and out.getpixel((5, 5)) == (1, 2, 3)
        assert out.info["dpi"][0] == pytest.approx(300)


def test_a_picture_that_fails_is_reported(monkeypatch):
    def translate(*args, **kwargs):
        raise errors.ServiceError("busy", 429)
    monkeypatch.setattr(embedded_pictures, "translate_picture", translate)
    monkeypatch.setattr(ocr, "is_configured", lambda: True)
    source = io.BytesIO()
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("word/media/image1.png", _photo())
    result = embedded_pictures.translate_office_pictures(source.getvalue(), ".docx", "hi")
    outcome = routes.Outcome(b"", ".docx", "x", 100, 1)
    outcome.add_pictures(result)
    assert result.failed == 1 and "1 picture(s) in this file could not be read" in outcome.notices()


# ---------- Word, CSV, names ----------

def _docx(body):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("word/document.xml", f'<w:document xmlns:w="urn:w"><w:p>{body}</w:p></w:document>')
    return out.getvalue()


@pytest.mark.parametrize("empty", ['<w:t xml:space="preserve" />', '<w:t xml:space="preserve"/>', "<w:t/>"])
def test_an_empty_run_does_not_break_the_word_file(empty):
    source = _docx(f"<w:r>{empty}</w:r><w:r><w:t>नमस्ते Customer Service</w:t></w:r>")
    out = le.finish_office_file(source, ".docx", lambda pieces: ["ग्राहक सेवा" for _ in pieces], "hi")
    xml = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()
    minidom.parseString(xml.encode())
    assert "नमस्ते ग्राहक सेवा" in xml and empty in xml


def test_repair_keeps_quotes_and_apostrophes():
    token = text_repair._FORMATS[".docx"][0]
    xml = text_repair._repair_xml("<w:p><w:r><w:t>&quot;बजााज&quot; it&#8217;s</w:t></w:r></w:p>", token)
    assert '"बजाज" it’s' in xml and "&amp;" not in xml


def test_a_comma_in_a_translation_does_not_add_a_csv_column():
    source = 'नाम,विवरण\r\nराम,Customer Service\r\n"सीता","Help Desk"\r\n'.encode()
    out = le.finish_text_file(source, ".csv", lambda pieces: ['सेवा, "सहायता"' for _ in pieces], "hi").decode()
    import csv
    rows = list(csv.reader(io.StringIO(out, newline="")))
    assert rows == [["नाम", "विवरण"], ["राम", 'सेवा, "सहायता"'], ["सीता", 'सेवा, "सहायता"']]


def test_a_short_name_does_not_split_other_words(monkeypatch):
    monkeypatch.setattr(glossary, "terms", lambda: ["AI"])
    span = '<span class="notranslate">AI</span>'
    assert glossary.restore(f"He said the {span} plan is explained") == "He said the AI plan is explained"
    assert glossary.restore(f"बीमा{span}सादर, {span}.") == "बीमा AI सादर, AI."


def test_mizo_is_written_in_latin_letters():
    text = "He policy hian chhungkaw zawng zawng a huam a ni."
    assert quality_check.check(text.encode(), ".txt", "lus").leftover_words == 0


# ---------- Azure ----------

def _answer(status, body=b"{}", **headers):
    response = requests.Response()
    response.status_code, response._content = status, body
    response.headers.update(headers)
    return response


def test_a_busy_azure_is_asked_again(monkeypatch):
    waits, answers = [], [_answer(429, **{"Retry-After": "7"}), requests.ConnectionError("cut"), _answer(200)]

    def request(*args, **kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(requests, "request", request)
    monkeypatch.setattr(job, "wait", waits.append)
    assert azure_http.send("Azure", "GET", "https://x").status_code == 200
    assert waits == [7, 2]


def test_a_timed_out_request_is_not_paid_for_twice(monkeypatch):
    calls = []

    def request(*args, **kwargs):
        calls.append(1)
        raise requests.ReadTimeout("slow")
    monkeypatch.setattr(requests, "request", request)
    with pytest.raises(errors.ServiceError):
        azure_http.send("Azure", "POST", "https://x")
    assert len(calls) == 1


def test_batches_stay_within_azures_limit_with_markup(monkeypatch):
    monkeypatch.setattr(glossary, "terms", lambda: ["Bajaj"])
    texts = ["Bajaj plan covers your family and more. " * 10] * 200
    batches = list(azure_text_translator._batches(texts))
    assert [t for batch in batches for t in batch] == texts
    assert max(sum(len(glossary.protect(t)) for t in batch) for batch in batches) <= 50000


@pytest.mark.parametrize("body", [b'{"error": "denied"}', b"[]", b"<html>"])
def test_any_error_answer_can_be_read(body):
    assert "403" in errors.azure_error_message(_answer(403, body))


# ---------- the route ----------

class _Request:
    def __init__(self, gone=False):
        self.headers, self.client, self.gone = {"X-Client-Id": "browser-12345"}, None, gone

    async def is_disconnected(self):
        return self.gone


@pytest.fixture
def recorded(monkeypatch):
    records = []
    monkeypatch.setattr(history_service, "save", lambda _id, record, *files: records.append(record))
    monkeypatch.setattr(routes.audit_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(routes, "estimate_cost", lambda document, text, calls: document + text + calls)
    monkeypatch.setattr(limits, "check", lambda *a: None)
    return records


def _upload(name="a.txt", data=b"Hello there"):
    from fastapi import UploadFile
    return UploadFile(io.BytesIO(data), size=len(data), filename=name)


def _post(request, file=None):
    return asyncio.run(routes.translate(request, file or _upload(), "hi", None))


def test_an_unexpected_error_is_recorded_with_its_cost(monkeypatch, recorded):
    def broken(*args):
        job.billed(text_characters=40)
        raise ZeroDivisionError("a fault of ours")
    monkeypatch.setattr(routes, "translate_document", broken)
    with pytest.raises(HTTPException) as error:
        _post(_Request())
    assert error.value.status_code == 500 and "ours" not in error.value.detail
    assert recorded[0].status == "failed" and recorded[0].cost_inr == 40


def test_a_cancelled_translation_stops_before_the_next_azure_call(monkeypatch, recorded):
    def slow(*args):
        job.wait(10)  # cancelled long before
    monkeypatch.setattr(routes, "translate_document", slow)
    with pytest.raises(HTTPException) as error:
        _post(_Request(gone=True))
    assert error.value.status_code == 499 and recorded[0].error_message == routes.CANCELLED


def test_cancelling_reaches_the_thread_pools():
    running = job.start()
    work = job.for_threads(lambda: job.check())
    running.cancel()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as pool, pytest.raises(job.Cancelled):
        pool.submit(work).result()


def test_a_successful_translation_is_returned_and_recorded(monkeypatch, recorded):
    monkeypatch.setattr(routes, "translate_document", lambda *a: "नमस्ते".encode())
    response = _post(_Request(), _upload('odd"na\r\nme.txt'))
    assert response.status_code == 200 and response.body.decode() == "नमस्ते"
    assert "\n" not in response.headers["content-disposition"]
    assert recorded[0].status == "success" and recorded[0].cost_inr == 11


# ---------- limits, storage ----------

def test_hourly_limit(monkeypatch):
    monkeypatch.setattr(limits, "_recent", {})
    monkeypatch.setattr(limits.settings, "TRANSLATIONS_PER_HOUR_BROWSER", 2)
    limits.check("browser-1", "1.2.3.4")
    limits.check("browser-1", "1.2.3.4")
    with pytest.raises(errors.ServiceError) as error:
        limits.check("browser-1", "1.2.3.4")
    assert error.value.status_code == 429
    limits.check("browser-2", "1.2.3.4")  # another browser is not affected


def test_page_limits(monkeypatch):
    monkeypatch.setattr(limits, "_recent", {})
    monkeypatch.setattr(limits.settings, "MONTHLY_PAGE_LIMIT", 100)
    monkeypatch.setattr(limits.settings, "DAILY_PAGE_LIMIT_TOTAL", 500)
    pages = {"mine": 99, "all": 499}
    monkeypatch.setattr(limits, "_pages_since", lambda start, client=None: pages["mine" if client else "all"])
    limits.check("browser-1", None)
    for key, limit in (("mine", 100), ("all", 500)):
        pages.update(mine=0, all=0)
        pages[key] = limit
        with pytest.raises(errors.ServiceError):
            limits.check("browser-1", None)


@pytest.fixture
def spent(monkeypatch):
    """A ₹100 limit; set spent["inr"] to what the user has used."""
    used = {"inr": 0.0}
    monkeypatch.setattr(limits, "_recent", {})
    monkeypatch.setattr(limits.settings, "MONTHLY_COST_LIMIT_INR", 100.0)
    monkeypatch.setattr(limits, "_spent_this_month", lambda client: used["inr"])
    prices = {key: float(value) for key, (value, _) in usage_service.DEFAULT_PRICES.items()}
    monkeypatch.setattr(usage_service, "get_prices", lambda: prices)
    return used


@pytest.mark.parametrize("inr, percent", [(0, 0), (0.5, 1), (35, 35), (99.9, 99), (100, 100), (130, 100)])
def test_the_monthly_limit_is_shown_as_a_percentage_only(spent, inr, percent):
    spent["inr"] = inr
    allowance = limits.monthly_allowance("browser-1")
    assert allowance["used_percent"] == percent
    assert set(allowance) == {"enabled", "used_percent", "resets_on"}  # no amount in rupees


def test_translation_stops_when_the_monthly_limit_is_used(spent):
    spent["inr"] = 99.9
    limits.check("browser-1", None)
    spent["inr"] = 100
    with pytest.raises(errors.ServiceError) as error:
        limits.check("browser-1", None)
    assert error.value.status_code == 429 and "₹" not in error.value.message


def test_a_file_costing_more_than_is_left_is_refused_before_azure(monkeypatch, recorded, spent):
    sent = []
    monkeypatch.setattr(routes, "translate_document", lambda *a: sent.append(1) or b"ok")
    ten_pages = b"x" * 30000  # about 51% of the limit
    spent["inr"] = 60
    with pytest.raises(HTTPException) as error:
        _post(_Request(), _upload(data=ten_pages))
    assert error.value.status_code == 429 and "51%" in error.value.detail and "used 60%" in error.value.detail
    assert not sent and recorded[0].cost_inr == 0
    spent["inr"] = 40
    assert _post(_Request(), _upload(data=ten_pages)).status_code == 200


def test_the_cost_of_a_pdf_is_estimated_from_its_text_and_scans(spent):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Hello there")
        picture = io.BytesIO()
        Image.new("RGB", (50, 50), "white").save(picture, "PNG")
        pdf.new_page().insert_image(pymupdf.Rect(0, 0, 500, 700), stream=picture.getvalue())
        content = pdf.tobytes()
    assert usage_service.estimate_file_cost(content, ".pdf") == usage_service.estimate_cost(
        text_characters=11 + 3000, ocr_calls=1)
    assert usage_service.estimate_file_cost(b"not a pdf", ".pdf") == 0


def test_a_file_that_unpacks_to_gigabytes_is_refused(monkeypatch):
    monkeypatch.setattr(file_validator, "MAX_UNPACKED_BYTES", 10)
    with pytest.raises(HTTPException) as error:
        file_validator.check_unpacked_size(_docx("<w:r><w:t>text</w:t></w:r>"), ".docx")
    assert error.value.status_code == 413


def test_an_upload_that_says_it_is_too_large_is_not_received():
    sent = []

    async def send(message):
        sent.append(message)
    scope = {"type": "http", "headers": [(b"content-length", b"999")]}
    asyncio.run(BodyLimit(None, max_bytes=100)(scope, None, send))
    assert sent[0]["status"] == 413


def test_a_storage_failure_keeps_the_record(monkeypatch):
    saved = []

    def broken(*args):
        raise RuntimeError("Blob Storage unreachable")  # Azure's errors are not OSError
    monkeypatch.setattr(file_store, "save", broken)
    monkeypatch.setattr(file_store, "delete_all", lambda _id: True)
    monkeypatch.setattr(history_service, "_insert", lambda *args: saved.append(args))
    history_service.save("x", history_service.TranslationRecord(None, "a.pdf", ".pdf", 1, None, "hi"), b"a", b"b")
    assert saved[0][-2:] == (None, None)


def test_a_failed_delete_stays_queued(monkeypatch):
    finished = []

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, _query, values): finished.extend(values[0])
    monkeypatch.setattr(history_service, "get_connection", Connection)
    monkeypatch.setattr(file_store, "delete_all", lambda translation_id: translation_id != "stuck")
    history_service._delete_files(["gone", "stuck"])
    assert finished == ["gone"]


@pytest.mark.parametrize("exists", [True, False])
def test_the_container_is_created_only_when_missing(monkeypatch, exists):
    from azure.storage.blob import BlobServiceClient
    created = []

    class Container:
        def exists(self): return exists
        def create_container(self): created.append(1)

    class Service:
        def get_container_client(self, _name): return Container()
    monkeypatch.setattr(BlobServiceClient, "from_connection_string", lambda *a, **k: Service())
    monkeypatch.setattr(file_store, "_container", None)
    file_store._blob_container()
    assert len(created) == (0 if exists else 1)

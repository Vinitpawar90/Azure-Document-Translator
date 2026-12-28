"""Azure calls wait and try again while Azure answers 429 (too many requests) or 503 (busy).

The free tier of Document Intelligence allows only a few calls a second, and pictures in a
file are read several at a time, so some were refused with 429 and left untranslated
("Could not translate the text in picture 47"). Azure is never called here: requests.request
is replaced by a stand-in that answers from a list, and waiting is recorded instead of slept.
"""
import json

import pytest
import requests

from app.services import azure_docintel_ocr, azure_http, azure_text_translator, azure_translator
from app.services.errors import ServiceError


def _response(status, body=None, headers=None):
    response = requests.Response()
    response.status_code = status
    response.headers.update(headers or {})
    response._content = json.dumps(body if body is not None else {}).encode()
    return response


def _busy(**headers):
    return _response(429, {"error": {"code": "429", "message": "exceeded call rate limit"}}, headers)


@pytest.fixture
def azure(monkeypatch):
    """Answers each request with the next response from `azure.answers`; records the calls and waits."""
    class Fake:
        answers = []
        calls = []
        waits = []

    def request(method, url, **kwargs):
        Fake.calls.append((method, url))
        return Fake.answers.pop(0)

    monkeypatch.setattr(azure_http.requests, "request", request)
    monkeypatch.setattr(azure_http, "_sleep", Fake.waits.append)
    monkeypatch.setattr(azure_docintel_ocr.time, "sleep", lambda seconds: None)  # polling interval
    monkeypatch.setattr(azure_http.random, "uniform", lambda low, high: 1.0)  # no random extra
    for name, value in {
        "AZURE_DOCINTEL_KEY": "key", "AZURE_DOCINTEL_ENDPOINT": "https://docintel.test",
        "AZURE_TRANSLATOR_KEY": "key", "AZURE_TRANSLATOR_REGION": "centralindia",
        "AZURE_TRANSLATOR_ENDPOINT": "https://translator.test",
    }.items():
        monkeypatch.setattr(azure_docintel_ocr.settings, name, value)
    return Fake


# ---------- the shared helper ----------

def test_busy_answers_are_tried_again_after_the_wait_azure_asks_for(azure):
    azure.answers = [_busy(**{"Retry-After": "1"}), _busy(**{"retry-after-ms": "2500"}), _response(200, {"ok": 1})]
    response = azure_http.send("GET", "https://azure.test", service="Test")
    assert response.status_code == 200
    assert len(azure.calls) == 3
    assert azure.waits == [1.0, 2.5]


def test_without_advice_the_wait_doubles(azure):
    azure.answers = [_response(503), _response(503), _response(503), _response(200)]
    assert azure_http.send("GET", "https://azure.test", service="Test").status_code == 200
    assert azure.waits == [1.0, 2.0, 4.0]


def test_other_answers_are_returned_at_once(azure):
    for status in (200, 202, 400, 401, 404, 500):
        azure.answers, azure.calls = [_response(status)], []
        assert azure_http.send("POST", "https://azure.test", service="Test").status_code == status
        assert len(azure.calls) == 1 and azure.waits == []


def test_gives_up_after_the_last_attempt(azure):
    azure.answers = [_busy() for _ in range(azure_http.MAX_ATTEMPTS)]
    response = azure_http.send("GET", "https://azure.test", service="Test")
    assert response.status_code == 429
    assert len(azure.calls) == azure_http.MAX_ATTEMPTS


def test_never_waits_longer_than_the_total_limit(azure):
    azure.answers = [_busy(**{"Retry-After": "30"}) for _ in range(azure_http.MAX_ATTEMPTS)]
    assert azure_http.send("GET", "https://azure.test", service="Test").status_code == 429
    assert sum(azure.waits) <= azure_http.MAX_TOTAL_WAIT_SECONDS
    assert all(wait <= azure_http.MAX_WAIT_SECONDS for wait in azure.waits)


def test_a_date_in_retry_after_falls_back_to_the_doubling_wait(azure):
    azure.answers = [_busy(**{"Retry-After": "Wed, 24 Dec 2026 10:00:00 GMT"}), _response(200)]
    azure_http.send("GET", "https://azure.test", service="Test")
    assert azure.waits == [1.0]


def test_network_failure_is_a_service_error(monkeypatch):
    def fail(method, url, **kwargs):
        raise requests.ConnectionError("no route")

    monkeypatch.setattr(azure_http.requests, "request", fail)
    with pytest.raises(ServiceError, match="Could not reach Test"):
        azure_http.send("GET", "https://azure.test", service="Test")


# ---------- every Azure caller uses it ----------

def test_ocr_of_a_picture_survives_the_free_tier_rate_limit(azure):
    """What happened to picture 47: the submit was refused with 429, then accepted."""
    line = {"content": "नमस्ते", "polygon": [0, 0, 10, 0, 10, 5, 0, 5]}
    azure.answers = [
        _busy(**{"Retry-After": "1"}),
        _response(202, headers={"Operation-Location": "https://docintel.test/result/1"}),
        _busy(),  # the polling call can be refused too
        _response(200, {"status": "succeeded", "analyzeResult": {"pages": [{"lines": [line]}]}}),
    ]
    lines = azure_docintel_ocr.read_text_lines(b"picture")
    assert [l.text for l in lines] == ["नमस्ते"]
    assert [method for method, _ in azure.calls] == ["POST", "POST", "GET", "GET"]


def test_ocr_reports_the_rate_limit_when_azure_stays_busy(azure):
    azure.answers = [_busy() for _ in range(azure_http.MAX_ATTEMPTS)]
    with pytest.raises(ServiceError) as error:
        azure_docintel_ocr.read_text_lines(b"picture")
    assert error.value.status_code == 429


def test_text_translation_survives_the_rate_limit(azure, monkeypatch):
    monkeypatch.setattr(azure_text_translator.leftover_english, "finish_texts",
                        lambda translations, translate, target: translations)
    azure.answers = [_busy(), _response(200, [{"translations": [{"text": "नमस्ते"}]}])]
    assert azure_text_translator.translate_texts(["Hello"], "hi") == ["नमस्ते"]
    assert len(azure.calls) == 2


def test_document_translation_survives_the_rate_limit(azure, monkeypatch):
    monkeypatch.setattr(azure_translator.glossary, "tsv", lambda: "")
    translated = _response(200)
    translated._content = b"translated file"
    azure.answers = [_response(503), translated]
    assert azure_translator.translate_document(b"file", "a.docx", "application/x", "hi") == b"translated file"
    assert len(azure.calls) == 2

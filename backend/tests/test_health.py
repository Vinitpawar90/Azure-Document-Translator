"""Health checks: /api/health/live, /api/health/ready and /api/health.

Docker (and later a load balancer) sends traffic only while /ready passes, so it must
fail when the backend cannot serve, and /live must not depend on anything outside.
"""
import json

from app import main


def _body(response):
    return response.status_code, json.loads(response.body)


def test_live_needs_nothing_outside_the_process(monkeypatch):
    monkeypatch.setattr(main, "is_ready", lambda: (_ for _ in ()).throw(AssertionError("database called")))
    assert main.health_live() == {"status": "ok"}


def test_ready_when_database_answers_and_azure_is_set(monkeypatch):
    monkeypatch.setattr(main, "is_ready", lambda: True)
    monkeypatch.setattr(main.settings, "missing_values", lambda: [])
    status, body = _body(main.health_ready())
    assert status == 200
    assert body == {"status": "ready", "checks": {"database": True, "azure_translator": True}}


def test_not_ready_without_the_database(monkeypatch):
    monkeypatch.setattr(main, "is_ready", lambda: False)
    monkeypatch.setattr(main.settings, "missing_values", lambda: [])
    status, body = _body(main.health_ready())
    assert status == 503
    assert body["checks"]["database"] is False


def test_not_ready_without_azure_settings(monkeypatch):
    monkeypatch.setattr(main, "is_ready", lambda: True)
    monkeypatch.setattr(main.settings, "missing_values", lambda: ["AZURE_TRANSLATOR_KEY"])
    status, body = _body(main.health_ready())
    assert status == 503
    assert body["checks"]["azure_translator"] is False


def test_database_check_gives_up_instead_of_hanging(monkeypatch):
    from app.database import db

    class Pool:
        def connection(self, timeout=None):
            assert timeout is not None and timeout <= 5  # a health check must answer quickly
            raise TimeoutError("no database")

    monkeypatch.setattr(db, "_get_pool", lambda: Pool())
    assert db.is_ready() is False

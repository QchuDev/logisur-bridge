"""Configuration: what comes from the environment, the single Expreso client and CORS."""
from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.expreso.client import ExpresoClient
from app.config.settings import Settings
from app.main import create_app


def make_settings(**changes) -> Settings:
    values = {"expreso_api_key": "test-key", **changes}
    return Settings(_env_file=None, **values)


def test_settings_have_defaults_and_read_the_environment(monkeypatch):
    defaults = make_settings()
    assert defaults.db_path == Path("data/logisur.db")
    assert defaults.expreso_max_attempts == 3
    assert defaults.cors_origins == ["http://localhost:5173"]

    monkeypatch.setenv("DB_PATH", "/tmp/other.db")
    monkeypatch.setenv("EXPRESO_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")
    changed = make_settings()

    assert changed.db_path == Path("/tmp/other.db")
    assert changed.expreso_max_attempts == 5
    assert changed.cors_origins == ["http://a.test", "http://b.test"]


def test_the_app_creates_one_expreso_client_and_closes_it_on_shutdown(monkeypatch):
    closed = []
    monkeypatch.setattr(ExpresoClient, "close", lambda self: closed.append(self))
    app = create_app(make_settings())

    with TestClient(app):
        client = app.state.expreso_client
        assert isinstance(client, ExpresoClient)
        assert closed == []

    assert closed == [client]


def test_an_allowed_origin_gets_the_cors_headers_and_another_one_does_not():
    app = create_app(make_settings(cors_origins=["http://monitor.test"]))
    preflight = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}

    with TestClient(app) as client:
        allowed = client.options("/shipments", headers={"Origin": "http://monitor.test", **preflight})
        other = client.options("/shipments", headers={"Origin": "http://evil.test", **preflight})
        simple = client.get("/nope", headers={"Origin": "http://monitor.test"})  # any path, no database

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://monitor.test"
    assert "access-control-allow-origin" not in other.headers
    assert simple.headers["access-control-allow-origin"] == "http://monitor.test"

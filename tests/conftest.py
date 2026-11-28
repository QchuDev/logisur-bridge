import json
import os
from pathlib import Path

# `app.main` reads the settings when it is imported, and the API key has no default.
os.environ.setdefault("EXPRESO_API_KEY", "test-key")

import pytest
from fastapi.testclient import TestClient

from app.adapters.sqlite_store import Store
from app.config.settings import get_settings
from app.dependencies import get_shipment_service, get_store
from app.main import app
from app.services.shipment_service import ShipmentService
from tests.fakes import FakeGateway

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_EXPORT = ROOT / "docs" / "consigna" / "caso-expreso-kit" / "remitos_2026-09-30.json"


@pytest.fixture(autouse=True)
def settings_env(monkeypatch):
    """Tests never depend on the developer's .env file."""
    monkeypatch.setenv("EXPRESO_API_KEY", "test-key")
    monkeypatch.setenv("EXPRESO_BASE_URL", "http://expreso.test")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def sample_export() -> list[dict]:
    return json.loads(SAMPLE_EXPORT.read_text(encoding="utf-8"))


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "test.db")


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def client(store, gateway):
    """The API with a temporary database and a fake Expreso."""
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_shipment_service] = lambda: ShipmentService(gateway, store)
    yield TestClient(app)
    app.dependency_overrides.clear()

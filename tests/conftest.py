import json
from pathlib import Path

import pytest

from app.config import get_settings
from app.domain.event import EventType
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.repositories.event_repository import EventRepository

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
def repository(tmp_path) -> DeliveryNoteRepository:
    return DeliveryNoteRepository(tmp_path / "test.db")


@pytest.fixture
def events(tmp_path) -> EventRepository:
    return EventRepository(tmp_path / "test.db")


@pytest.fixture
def batch_id(events) -> str:
    """An open batch, as the load would have left it."""
    events.add("batch-1", EventType.STORED, "R-00000000")
    return "batch-1"

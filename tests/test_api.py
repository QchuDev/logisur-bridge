import pytest
from fastapi.testclient import TestClient

from app.controllers.delivery_notes_controller import (
    get_dispatch_service,
    get_event_repository,
    get_repository,
)
from app.domain.dto import ShipmentCreatedResponse
from app.domain.event import EventType
from app.exceptions import ExpresoUnavailableError
from app.main import app
from app.services.dispatch_service import DispatchService
from tests.helpers import PROVINCES, raw_note


class FakeExpresoClient:
    def __init__(self, unavailable: bool = False):
        self.unavailable = unavailable

    def get_provinces(self) -> list[str]:
        if self.unavailable:
            raise ExpresoUnavailableError("cannot read provinces: connection_error")
        return PROVINCES

    def create_shipment(self, payload: dict):
        ref = payload["external_ref"]
        return ShipmentCreatedResponse(tracking_id=f"AND-{ref}", external_ref=ref)


@pytest.fixture
def client(repository, events):
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_event_repository] = lambda: events
    app.dependency_overrides[get_dispatch_service] = lambda: DispatchService(
        repository, FakeExpresoClient(), events
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def load(client, notes) -> dict:
    response = client.post("/delivery-notes", json=notes)
    assert response.status_code == 202
    return response.json()


def test_load_returns_the_counts_and_the_batch_id(client, sample_export):
    body = load(client, sample_export)

    assert body.pop("batch_id")
    assert body == {
        "received": 51, "other_carrier": 27, "invalid": 3, "duplicates": 1, "stored": 20,
    }


def test_load_rejects_a_body_that_is_not_a_list_of_notes(client):
    assert client.post("/delivery-notes", json={"nro_remito": "R-1"}).status_code == 422
    assert client.post("/delivery-notes", json=[{"nro_remito": "R-1"}]).status_code == 422


def test_load_then_dispatch_end_to_end(client, sample_export, events):
    batch_id = load(client, sample_export)["batch_id"]

    response = client.post("/delivery-notes/dispatch", params={"batch_id": batch_id})

    assert response.status_code == 200
    assert response.json() == {
        "batch_id": batch_id,
        "pending": 20, "sent": 20, "already_existed": 0, "rejected": 0, "failed": 0,
    }
    assert events.counts(batch_id) == {
        "IGNORED": 27, "INVALID": 3, "DUPLICATE": 1, "STORED": 20, "SENT": 20,
    }
    assert events.is_finished(batch_id)


def test_the_whole_flow_can_be_run_twice_without_duplicating(client, sample_export):
    first = load(client, sample_export)["batch_id"]
    client.post("/delivery-notes/dispatch", params={"batch_id": first})

    second_load = load(client, sample_export)
    second_dispatch = client.post(
        "/delivery-notes/dispatch", params={"batch_id": second_load["batch_id"]}
    ).json()

    assert second_load["stored"] == 0
    assert second_load["duplicates"] == 21
    assert second_dispatch["pending"] == 0


def test_dispatch_requires_a_batch_id(client):
    assert client.post("/delivery-notes/dispatch").status_code == 422


def test_dispatch_of_an_unknown_batch_is_404(client):
    response = client.post("/delivery-notes/dispatch", params={"batch_id": "nope"})
    assert response.status_code == 404


def test_dispatch_of_a_finished_batch_is_409(client, sample_export):
    batch_id = load(client, sample_export)["batch_id"]
    client.post("/delivery-notes/dispatch", params={"batch_id": batch_id})

    response = client.post("/delivery-notes/dispatch", params={"batch_id": batch_id})

    assert response.status_code == 409


def test_dispatch_returns_502_and_keeps_the_batch_open_when_expreso_is_down(
    client, repository, events
):
    app.dependency_overrides[get_dispatch_service] = lambda: DispatchService(
        repository, FakeExpresoClient(unavailable=True), events
    )
    batch_id = load(client, [raw_note()])["batch_id"]

    response = client.post("/delivery-notes/dispatch", params={"batch_id": batch_id})

    assert response.status_code == 502
    assert "provinces" in response.json()["detail"]
    assert len(repository.get_pending()) == 1  # still pending, nothing lost
    assert not events.is_finished(batch_id)
    assert EventType.BATCH_FINISHED not in events.counts(batch_id)

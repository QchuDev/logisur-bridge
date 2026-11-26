import pytest
from fastapi.testclient import TestClient

from app.clients.expreso_client import ExpresoUnavailableError
from app.controllers.delivery_notes_controller import (
    get_dispatch_service,
    get_repository,
)
from app.domain.dto import ShipmentCreatedResponse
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
def client(repository):
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_dispatch_service] = lambda: DispatchService(
        repository, FakeExpresoClient()
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_load_returns_the_counts(client, sample_export):
    response = client.post("/delivery-notes", json=sample_export)

    assert response.status_code == 202
    assert response.json() == {
        "received": 51, "other_carrier": 27, "invalid": 3, "duplicates": 1, "stored": 20,
    }


def test_load_rejects_a_body_that_is_not_a_list_of_notes(client):
    assert client.post("/delivery-notes", json={"nro_remito": "R-1"}).status_code == 422
    assert client.post("/delivery-notes", json=[{"nro_remito": "R-1"}]).status_code == 422


def test_load_then_dispatch_end_to_end(client, sample_export):
    client.post("/delivery-notes", json=sample_export)

    response = client.post("/delivery-notes/dispatch")

    assert response.status_code == 200
    assert response.json() == {
        "pending": 20, "sent": 20, "already_existed": 0, "rejected": 0, "failed": 0,
    }


def test_the_whole_flow_can_be_run_twice_without_duplicating(client, sample_export):
    client.post("/delivery-notes", json=sample_export)
    client.post("/delivery-notes/dispatch")

    second_load = client.post("/delivery-notes", json=sample_export).json()
    second_dispatch = client.post("/delivery-notes/dispatch").json()

    assert second_load["stored"] == 0
    assert second_load["duplicates"] == 21
    assert second_dispatch["pending"] == 0


def test_dispatch_with_nothing_loaded(client):
    assert client.post("/delivery-notes/dispatch").json()["pending"] == 0


def test_dispatch_returns_502_when_expreso_is_unavailable(client, repository):
    app.dependency_overrides[get_dispatch_service] = lambda: DispatchService(
        repository, FakeExpresoClient(unavailable=True)
    )
    client.post("/delivery-notes", json=[raw_note()])

    response = client.post("/delivery-notes/dispatch")

    assert response.status_code == 502
    assert "provinces" in response.json()["detail"]
    assert len(repository.get_pending()) == 1  # still pending, nothing lost

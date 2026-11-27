from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.dependencies import (
    get_dispatch_service,
    get_event_repository,
    get_repository,
    get_status_service,
)
from app.domain.dto import (
    ErrorResponse,
    ExpresoShipmentStatus,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ShipmentStatusResponse,
)
from app.domain.event import EventType
from app.main import app
from app.services.dispatch_service import DispatchService
from app.services.status_service import StatusService
from tests.helpers import PROVINCES, api_result, raw_note


class FakeExpresoClient:
    def __init__(self, unavailable: bool = False):
        self.unavailable = unavailable

    def get_provinces(self):
        if self.unavailable:
            return api_result(ErrorResponse(error="connection_error"), http_status=None, attempts=3)
        return api_result(ProvincesResponse(provinces=PROVINCES))

    def create_shipment(self, payload: dict):
        ref = payload["external_ref"]
        return api_result(ShipmentCreatedResponse(tracking_id=f"AND-{ref}", external_ref=ref))

    def get_shipment_status(self, tracking_id: str):
        if tracking_id == "AND-R-10000466":
            return api_result(ErrorResponse(error="not_found"), http_status=404)
        return api_result(
            ShipmentStatusResponse(
                tracking_id=tracking_id,
                external_ref=tracking_id.removeprefix("AND-"),
                status=ExpresoShipmentStatus.IN_TRANSIT,
                estimated_delivery=date(2026, 10, 2),
            )
        )


@pytest.fixture
def client(repository, events):
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_event_repository] = lambda: events
    app.dependency_overrides[get_dispatch_service] = lambda: DispatchService(
        repository, FakeExpresoClient(), events
    )
    app.dependency_overrides[get_status_service] = lambda: StatusService(
        repository, FakeExpresoClient()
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


# --- GET /batches/{batch_id} ---------------------------------------------------


def test_batch_log_of_a_finished_batch(client, sample_export):
    batch_id = load(client, sample_export)["batch_id"]
    client.post("/delivery-notes/dispatch", params={"batch_id": batch_id})

    response = client.get(f"/batches/{batch_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["batch_id"] == batch_id
    assert body["finished"] is True
    assert body["counts"] == {
        "IGNORED": 27, "INVALID": 3, "DUPLICATE": 1, "STORED": 20, "SENT": 20,
    }
    assert len(body["events"]) == 51 + 20 + 1  # one per note, one per sent note, the closing
    assert body["events"][-1]["type"] == "BATCH_FINISHED"


def test_batch_log_of_an_open_batch(client, sample_export):
    batch_id = load(client, sample_export)["batch_id"]

    body = client.get(f"/batches/{batch_id}").json()

    assert body["finished"] is False
    assert "SENT" not in body["counts"]


def test_batch_log_keeps_the_reason_of_an_invalid_note(client, sample_export):
    batch_id = load(client, sample_export)["batch_id"]

    events = client.get(f"/batches/{batch_id}").json()["events"]

    invalid = {e["note_number"]: e["detail"]["errors"][0]["field"]
               for e in events if e["type"] == "INVALID"}
    assert invalid == {
        "R-10000477": "recipient.zip_code",
        "R-10000516": "recipient.street",
        "R-10000541": "packages",
    }


def test_batch_log_of_an_unknown_batch_is_404(client):
    assert client.get("/batches/nope").status_code == 404


# --- GET /delivery-notes/status ------------------------------------------------


def test_status_lists_the_sent_notes(client, sample_export):
    batch_id = load(client, sample_export)["batch_id"]
    client.post("/delivery-notes/dispatch", params={"batch_id": batch_id})

    response = client.get("/delivery-notes/status")

    assert response.status_code == 200
    states = response.json()
    assert len(states) == 20
    ok = next(s for s in states if s["note_number"] == "R-10000469")
    assert ok == {
        "note_number": "R-10000469",
        "tracking_id": "AND-R-10000469",
        "status": "IN_TRANSIT",
        "estimated_delivery": "2026-10-02",
        "error": None,
    }


def test_status_reports_the_error_of_a_note_expreso_cannot_answer(client, sample_export):
    batch_id = load(client, sample_export)["batch_id"]
    client.post("/delivery-notes/dispatch", params={"batch_id": batch_id})

    states = client.get("/delivery-notes/status").json()

    failed = next(s for s in states if s["note_number"] == "R-10000466")
    assert (failed["status"], failed["error"]) == (None, "not_found")


def test_status_is_empty_before_anything_is_sent(client, sample_export):
    load(client, sample_export)
    assert client.get("/delivery-notes/status").json() == []

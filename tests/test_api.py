import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_event_repository, get_shipment_service
from app.main import app
from app.services.shipment_service import ShipmentService
from tests.fakes import FakeGateway
from tests.helpers import raw_note


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def client(events, gateway):
    app.dependency_overrides[get_event_repository] = lambda: events
    app.dependency_overrides[get_shipment_service] = lambda: ShipmentService(gateway, events)
    yield TestClient(app)
    app.dependency_overrides.clear()


# --- POST /shipments -------------------------------------------------------------


def test_submit_the_export_returns_the_counts_and_the_batch_id(client, sample_export):
    response = client.post("/shipments", json=sample_export)

    assert response.status_code == 200
    body = response.json()
    assert body.pop("batch_id")
    assert body == {
        "received": 51, "ignored": 27, "invalid": 3, "duplicates": 1,
        "sent": 20, "already_existed": 0, "rejected": 0, "failed": 0,
    }


def test_submit_rejects_a_body_that_is_not_a_list_of_notes(client):
    assert client.post("/shipments", json={"nro_remito": "R-1"}).status_code == 422
    assert client.post("/shipments", json=[{"nro_remito": "R-1"}]).status_code == 422


def test_submitting_the_export_twice_does_not_duplicate_anything(client, sample_export, gateway):
    client.post("/shipments", json=sample_export)

    second = client.post("/shipments", json=sample_export).json()

    assert (second["sent"], second["already_existed"]) == (0, 20)
    assert len(gateway.created) == 20


def test_submit_accepts_a_single_note_with_english_field_names(client):
    note = {
        "note_number": "R-10000001",
        "note_date": "2026-09-30",
        "customer": "Textil Del Plata SRL",
        "recipient": {
            "name": "Ferretería El Tornillo", "street": "Sarmiento 3442", "city": "Córdoba",
            "province": "Córdoba", "zip_code": "5000", "phone": "1146366340",
        },
        "packages": 2,
        "weight_kg": 82.9,
        "volume_m3": 0.89,
        "declared_value": 1500.5,
        "carrier": "Expreso Andino",
        "service": "NORMAL",
    }

    response = client.post("/shipments", json=[note])

    assert response.status_code == 200
    assert response.json()["sent"] == 1


# --- GET /batches/{batch_id} -----------------------------------------------------


def test_the_batch_log_of_a_submission(client, sample_export):
    batch_id = client.post("/shipments", json=sample_export).json()["batch_id"]

    response = client.get(f"/batches/{batch_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["batch_id"] == batch_id
    assert body["finished"] is True
    assert body["counts"] == {
        "IGNORED": 27, "INVALID": 3, "DUPLICATE": 1, "SENT": 20, "STATUS_CHECKED": 20,
    }
    assert len(body["events"]) == 51 + 20 + 1
    assert body["events"][-1]["type"] == "BATCH_FINISHED"


def test_the_batch_log_shows_the_shipments_with_their_tracking_id_and_status(client):
    batch_id = client.post("/shipments", json=[raw_note(nro_remito="R-10000001")]).json()["batch_id"]

    events = client.get(f"/batches/{batch_id}").json()["events"]

    checked = next(e for e in events if e["type"] == "STATUS_CHECKED")
    assert checked["note_number"] == "R-10000001"
    assert checked["tracking_id"] == "AND-R-10000001"
    assert checked["shipment_status"] == "IN_TRANSIT"
    assert checked["occurred_at"].endswith("Z") or "+00:00" in checked["occurred_at"]


def test_the_batch_log_keeps_the_reason_of_an_invalid_note(client, sample_export):
    batch_id = client.post("/shipments", json=sample_export).json()["batch_id"]

    events = client.get(f"/batches/{batch_id}").json()["events"]

    invalid = {
        e["note_number"]: e["detail"]["errors"][0]["field"]
        for e in events
        if e["type"] == "INVALID"
    }
    assert invalid == {
        "R-10000477": "recipient.zip_code",
        "R-10000516": "recipient.street",
        "R-10000541": "packages",
    }


def test_the_batch_log_of_an_unknown_batch_is_404(client):
    assert client.get("/batches/nope").status_code == 404


def test_the_old_endpoints_are_gone(client):
    assert client.post("/delivery-notes", json=[]).status_code == 404
    assert client.post("/delivery-notes/dispatch").status_code == 404

"""The behavior of the whole API, through HTTP, before the refactor.

These tests are the safety net of the refactor: while code moves between modules
they must pass without being edited. They only use the endpoints and the fake gateway.
"""
from app.domain.dto import (
    ErrorResponse,
    ExpresoShipmentStatus,
    FieldError,
    ValidationErrorResponse,
)
from tests.fakes import status_result
from tests.helpers import api_result, raw_note


def test_a_full_day_through_the_api(client, gateway, sample_export):
    # 1. The export is submitted: what is not ours is ignored, the rest is validated and sent.
    first = client.post("/shipments", json=sample_export).json()
    assert {k: v for k, v in first.items() if k != "batch_id"} == {
        "received": 51, "ignored": 27, "invalid": 3, "duplicates": 1,
        "sent": 20, "already_existed": 0, "rejected": 0, "failed": 0,
    }

    # 2. Submitting it again creates nothing: Expreso answers 409 for each shipment.
    second = client.post("/shipments", json=sample_export).json()
    assert (second["sent"], second["already_existed"]) == (0, 20)
    assert len(gateway.created) == 20

    # 3. One shipment changes state in Expreso and the refresh picks it up.
    tracking_id = next(iter(gateway.created.values()))
    gateway.status_overrides[tracking_id] = status_result(tracking_id, ExpresoShipmentStatus.EXCEPTION)
    refreshed = client.post("/shipments/refresh").json()
    assert (refreshed["checked"], refreshed["failed"]) == (20, 0)

    # 4. The current state of every shipment, and the filter by status.
    shipments = client.get("/shipments").json()
    assert len(shipments) == 20
    assert {s["tracking_id"] for s in shipments} == set(gateway.created.values())
    assert [s["tracking_id"] for s in shipments if s["status"] == "EXCEPTION"] == [tracking_id]
    only_exceptions = client.get("/shipments", params={"status": "EXCEPTION"}).json()
    assert [s["tracking_id"] for s in only_exceptions] == [tracking_id]
    assert all(s["estimated_delivery"] == "2026-10-02" for s in shipments)

    # 5. The batches, newest first, each with its operation and counts.
    batches = client.get("/batches").json()
    assert [b["operation"] for b in batches] == ["refresh", "submit", "submit"]
    assert all(b["finished"] for b in batches)
    assert batches[2]["counts"]["SENT"] == 20
    assert batches[1]["counts"]["ALREADY_EXISTED"] == 20

    # 6. The log of one batch ends with its closing event, and the events can be filtered.
    report = client.get(f"/batches/{first['batch_id']}").json()
    assert report["finished"] is True
    assert report["events"][-1]["type"] == "BATCH_FINISHED"
    invalid = client.get(
        "/events", params={"type": "INVALID", "batch_id": first["batch_id"]}
    ).json()
    assert sorted(e["note_number"] for e in invalid) == ["R-10000477", "R-10000516", "R-10000541"]
    assert client.get("/batches/unknown").status_code == 404


def test_what_happens_to_notes_that_do_not_become_a_shipment(client, gateway):
    gateway.create_overrides["R-10000002"] = api_result(
        ValidationErrorResponse(
            error="validation_error",
            details=[FieldError(field="recipient.zip_code", message="required")],
        ),
        http_status=422,
        raw={"error": "validation_error",
             "details": [{"field": "recipient.zip_code", "message": "required"}]},
    )
    gateway.create_overrides["R-10000003"] = api_result(
        ErrorResponse(error="service_unavailable"), http_status=503, attempts=3,
        raw={"error": "service_unavailable"},
    )
    notes = [
        raw_note(nro_remito="R-10000001"),
        raw_note(nro_remito="R-10000002"),  # Expreso answers 422
        raw_note(nro_remito="R-10000003"),  # Expreso answers 503 after the retries
        raw_note(nro_remito="R-10000004", destinatario={"provincia": "Atlantis"}),
        raw_note(nro_remito="R-10000005", transportista="Correo Otro"),
    ]

    result = client.post("/shipments", json=notes).json()

    assert {k: v for k, v in result.items() if k != "batch_id"} == {
        "received": 5, "ignored": 1, "invalid": 0, "duplicates": 0,
        "sent": 1, "already_existed": 0, "rejected": 2, "failed": 1,
    }
    events = client.get(f"/batches/{result['batch_id']}").json()["events"]
    by_note: dict[str, list[dict]] = {}
    for event in events:
        by_note.setdefault(event["note_number"], []).append(event)

    assert [e["type"] for e in by_note["R-10000001"]] == ["SENT", "STATUS_CHECKED"]
    assert [e["type"] for e in by_note["R-10000002"]] == ["REJECTED"]
    assert by_note["R-10000002"][0]["detail"]["http_status"] == 422
    assert by_note["R-10000002"][0]["detail"]["error"] == "recipient.zip_code: required"
    assert [e["type"] for e in by_note["R-10000003"]] == ["FAILED"]
    assert by_note["R-10000003"][0]["detail"]["attempts"] == 3
    assert [e["type"] for e in by_note["R-10000004"]] == ["REJECTED"]
    assert by_note["R-10000004"][0]["detail"]["http_status"] is None  # no call was made
    assert by_note["R-10000004"][0]["detail"]["error"].startswith("unknown province")
    assert [e["type"] for e in by_note["R-10000005"]] == ["IGNORED"]
    assert list(gateway.created) == ["R-10000001"]


def test_without_provinces_nothing_is_sent_and_the_batch_still_closes(client, gateway):
    gateway.provinces_result = api_result(
        ErrorResponse(error="service_unavailable"), http_status=503, attempts=3
    )

    result = client.post("/shipments", json=[raw_note(nro_remito="R-10000001")]).json()

    assert (result["failed"], result["sent"]) == (1, 0)
    assert gateway.provinces_calls == 1
    assert gateway.created == {}
    assert client.get(f"/batches/{result['batch_id']}").json()["finished"] is True

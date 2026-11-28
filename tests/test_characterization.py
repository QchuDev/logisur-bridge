"""The behavior of the whole API, through HTTP, from the export to the log.

A day in the life of the bridge, with the fake gateway and a temporary database.
Only the endpoints are used to act; the store is read to see what was kept.
"""
from collections import Counter

from app.domain.shipment_status import ExpresoShipmentStatus
from tests.fakes import status_result
from tests.helpers import call_result, failure, raw_note

COUNTS = ("received", "ignored", "invalid", "duplicates", "sent", "already_existed", "rejected", "failed")


def counts(body: dict) -> dict:
    return {k: body[k] for k in COUNTS}


def test_a_full_day_through_the_api(client, gateway, store, sample_export):
    # 1. The export is submitted: what is not ours is ignored, the rest is validated and sent.
    first = client.post("/shipments", json=sample_export).json()
    assert counts(first) == {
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

    # 4. The shipments, and the filter by status.
    shipments = client.get("/shipments").json()["items"]
    assert len(shipments) == 20
    assert {s["tracking_id"] for s in shipments} == set(gateway.created.values())
    assert [s["tracking_id"] for s in shipments if s["status"] == "EXCEPTION"] == [tracking_id]
    only_exceptions = client.get("/shipments", params={"status": "EXCEPTION"}).json()["items"]
    assert [s["tracking_id"] for s in only_exceptions] == [tracking_id]
    assert all(s["estimated_delivery"] == "2026-10-02" for s in shipments)

    # 5. What was kept: a log row per call to Expreso, grouped in a batch per operation.
    log = store.log()
    assert Counter((e["operation"], e["action"]) for e in log) == {
        ("submit", "provinces"): 2,
        ("submit", "create"): 40,
        ("submit", "status"): 40,
        ("refresh", "status"): 20,
    }
    assert log[0]["batch_id"] == first["batch_id"]
    assert {e["batch_id"] for e in log} == {first["batch_id"], second["batch_id"], refreshed["batch_id"]}
    assert all(e["note_number"] for e in log if e["action"] != "provinces")
    # The notes that did not reach Expreso are only in the answer of the submission.
    assert sorted(r["note_number"] for r in first["results"] if r["outcome"] == "invalid") == [
        "R-10000477", "R-10000516", "R-10000541",
    ]
    assert not any(e["note_number"] in ("R-10000477", "R-10000516") for e in log)


def test_what_happens_to_notes_that_do_not_become_a_shipment(client, gateway, store):
    gateway.create_overrides["R-10000002"] = call_result(
        422,
        {"error": "validation_error",
         "details": [{"field": "recipient.zip_code", "message": "required"}]},
    )
    gateway.create_overrides["R-10000003"] = failure(503, "service_unavailable", attempts=3)
    notes = [
        raw_note(nro_remito="R-10000001"),
        raw_note(nro_remito="R-10000002"),  # Expreso answers 422
        raw_note(nro_remito="R-10000003"),  # Expreso answers 503 after the retries
        raw_note(nro_remito="R-10000004", destinatario={"provincia": "Atlantis"}),
        raw_note(nro_remito="R-10000005", transportista="Correo Otro"),
    ]

    result = client.post("/shipments", json=notes).json()

    assert counts(result) == {
        "received": 5, "ignored": 1, "invalid": 0, "duplicates": 0,
        "sent": 1, "already_existed": 0, "rejected": 2, "failed": 1,
    }
    assert [r["outcome"] for r in result["results"]] == [
        "sent", "rejected", "failed", "rejected", "ignored"
    ]
    failed = result["results"][2]
    assert (failed["http_status"], failed["reason"]) == (503, "service_unavailable")

    log = [(e["note_number"], e["action"], e["http_status"], e["attempts"]) for e in store.log()]
    assert log == [
        (None, "provinces", 200, 1),
        ("R-10000001", "create", 201, 1),
        ("R-10000001", "status", 200, 1),
        ("R-10000002", "create", 422, 1),
        ("R-10000003", "create", 503, 3),
    ]  # the unknown province and the other carrier never reached Expreso
    assert [s["note_number"] for s in client.get("/shipments").json()["items"]] == ["R-10000001"]


def test_without_provinces_nothing_is_sent(client, gateway, store):
    gateway.provinces_result = failure(503, "service_unavailable", attempts=3)

    result = client.post("/shipments", json=[raw_note(nro_remito="R-10000001")]).json()

    assert (result["failed"], result["sent"]) == (1, 0)
    assert result["results"][0]["reason"] == "provinces_unavailable: service_unavailable"
    assert gateway.provinces_calls == 1 and gateway.created == {}
    assert [(e["action"], e["http_status"]) for e in store.log()] == [("provinces", 503)]
    assert client.get("/shipments").json()["items"] == []


from app.domain.shipment_status import ExpresoShipmentStatus
from tests.fakes import status_result
from tests.helpers import call_result, failure, raw_note

# --- POST /shipments -------------------------------------------------------------


def test_submit_the_export_returns_the_counts_and_the_batch_id(client, sample_export):
    response = client.post("/shipments", json=sample_export)

    assert response.status_code == 200
    body = response.json()
    assert body.pop("batch_id")
    assert len(body.pop("results")) == 51
    assert body == {
        "received": 51, "ignored": 27, "invalid": 3, "duplicates": 1,
        "sent": 20, "already_existed": 0, "rejected": 0, "failed": 0,
    }


def test_submit_rejects_a_body_that_is_not_a_list(client):
    assert client.post("/shipments", json={"nro_remito": "R-1"}).status_code == 422
    assert client.post("/shipments", json="R-1").status_code == 422


def test_a_broken_note_does_not_stop_the_others(client, gateway):
    notes = [
        raw_note(nro_remito="R-10000001"),
        {k: v for k, v in raw_note(nro_remito="R-10000002").items() if k != "bultos"},
        "not a note",
        {"nro_remito": "R-10000004"},  # no carrier: we cannot tell if it is ours
        raw_note(nro_remito="R-10000005", transportista="Correo Otro", bultos=None),
        raw_note(nro_remito="R-10000006"),
    ]

    response = client.post("/shipments", json=notes)

    assert response.status_code == 200
    body = response.json()
    assert (body["received"], body["sent"], body["invalid"], body["ignored"]) == (6, 2, 3, 1)
    outcomes = [(r["position"], r["note_number"], r["outcome"]) for r in body["results"]]
    assert outcomes == [
        (0, "R-10000001", "sent"),
        (1, "R-10000002", "invalid"),
        (2, None, "invalid"),
        (3, "R-10000004", "invalid"),
        (4, "R-10000005", "ignored"),  # of another carrier: its data is not checked
        (5, "R-10000006", "sent"),
    ]
    errors = {r["position"]: [(e["field"], e["code"]) for e in r["errors"]] for r in body["results"]}
    assert errors[1] == [("packages", "missing")]
    assert errors[2] == [("", "not_an_object")]
    assert errors[3] == [("carrier", "missing")]
    assert list(gateway.created) == ["R-10000001", "R-10000006"]


def test_each_note_of_the_result_says_what_happened_to_it(client, gateway):
    gateway.create_overrides["R-10000002"] = call_result(
        422,
        {"error": "validation_error",
         "details": [{"field": "recipient.zip_code", "message": "required"}]},
    )
    gateway.create_overrides["R-10000003"] = failure(503, "service_unavailable", attempts=3)
    notes = [
        raw_note(nro_remito="R-10000001"),
        raw_note(nro_remito="R-10000002"),
        raw_note(nro_remito="R-10000003"),
        raw_note(nro_remito="R-10000004", destinatario={"provincia": "Atlantis"}),
        raw_note(nro_remito="R-10000001"),
    ]

    results = client.post("/shipments", json=notes).json()["results"]

    sent, rejected, failed, province, duplicate = results
    assert (sent["outcome"], sent["tracking_id"], sent["http_status"]) == ("sent", "AND-R-10000001", 201)
    assert (rejected["outcome"], rejected["http_status"]) == ("rejected", 422)
    assert [(e["field"], e["code"], e["message"]) for e in rejected["errors"]] == [
        ("recipient.zip_code", "rejected_by_expreso", "required")
    ]
    assert (failed["outcome"], failed["http_status"], failed["reason"]) == (
        "failed", 503, "service_unavailable"
    )
    assert failed["errors"] == []
    assert (province["outcome"], province["http_status"]) == ("rejected", None)
    assert [(e["field"], e["code"]) for e in province["errors"]] == [
        ("recipient.province", "unknown_province")
    ]
    assert (duplicate["outcome"], duplicate["note_number"]) == ("duplicate", "R-10000001")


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



# --- GET /shipments and POST /shipments/refresh ----------------------------------------


def test_get_shipments_lists_what_expreso_knows_with_its_last_status(client):
    client.post("/shipments", json=[raw_note(nro_remito="R-10000001")])

    [shipment] = client.get("/shipments").json()["items"]

    assert shipment["note_number"] == "R-10000001"
    assert shipment["tracking_id"] == "AND-R-10000001"
    assert shipment["status"] == "IN_TRANSIT"
    assert shipment["estimated_delivery"] == "2026-10-02"
    assert shipment["checked_at"]


def test_a_shipment_whose_status_could_not_be_read_is_listed_without_one(client, gateway):
    gateway.status_overrides["AND-R-10000001"] = failure(503, "service_unavailable", attempts=3)

    client.post("/shipments", json=[raw_note(nro_remito="R-10000001")])

    [shipment] = client.get("/shipments").json()["items"]
    assert (shipment["tracking_id"], shipment["status"], shipment["checked_at"]) == (
        "AND-R-10000001", None, None
    )


def test_get_shipments_can_be_filtered_by_status_and_refresh_updates_it(client, gateway):
    client.post("/shipments", json=[raw_note(nro_remito="R-10000001"), raw_note(nro_remito="R-10000002")])
    gateway.status_overrides["AND-R-10000002"] = status_result(
        "AND-R-10000002", ExpresoShipmentStatus.EXCEPTION
    )

    refreshed = client.post("/shipments/refresh").json()

    assert refreshed.pop("batch_id")
    assert refreshed == {"checked": 2, "failed": 0}
    in_transit = client.get("/shipments", params={"status": "IN_TRANSIT"}).json()["items"]
    exceptions = client.get("/shipments", params={"status": "EXCEPTION"}).json()["items"]
    assert [s["note_number"] for s in in_transit] == ["R-10000001"]
    assert [s["note_number"] for s in exceptions] == ["R-10000002"]
    assert client.get("/shipments", params={"status": "NOPE"}).status_code == 422


def test_reads_on_an_empty_database_return_nothing(client):
    assert client.get("/shipments").json()["items"] == []
    assert client.post("/shipments/refresh").json()["checked"] == 0


def test_the_endpoints_of_the_old_designs_are_gone(client):
    for path in ("/batches", "/batches/x", "/events", "/delivery-notes"):
        assert client.get(path).status_code == 404
    assert client.post("/delivery-notes/dispatch").status_code == 404

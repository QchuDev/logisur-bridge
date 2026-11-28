import sqlite3
from datetime import UTC, datetime

import pytest

from app.adapters.expreso.mapper import to_shipment_payload
from app.adapters.sqlite_store import Call, Store
from tests.fakes import status_result
from tests.helpers import PROVINCES, call_result, failure, make_note


def payload(ref: str = "R-10000001", **recipient) -> dict:
    return to_shipment_payload(make_note(nro_remito=ref, destinatario=recipient), PROVINCES)


def create(ref: str = "R-10000001", tracking_id: str = "AND1", http_status: int = 201, **recipient):
    body = {"tracking_id": tracking_id, "external_ref": ref}
    return Call(
        action="create", result=call_result(http_status, body), note_number=ref,
        tracking_id=tracking_id, request=payload(ref, **recipient),
    )


def status(ref: str = "R-10000001", tracking_id: str = "AND1", state="IN_TRANSIT"):
    result = status_result(tracking_id)
    result = call_result(200, {**result.body, "status": state})
    return Call(action="status", result=result, note_number=ref, tracking_id=tracking_id)


def shipment(store: Store, ref: str = "R-10000001") -> dict:
    return next(s for s in store.list_shipments() if s["note_number"] == ref)


def test_a_created_shipment_goes_to_the_log_and_to_the_shipments(store):
    store.record("b1", "submit", [create(), status()])

    first, second = store.log()
    assert (first["batch_id"], first["operation"], first["action"]) == ("b1", "submit", "create")
    assert (first["note_number"], first["http_status"], first["attempts"]) == ("R-10000001", 201, 1)
    assert first["request"]["external_ref"] == "R-10000001"
    assert first["response"] == {"tracking_id": "AND1", "external_ref": "R-10000001"}
    assert (second["action"], second["tracking_id"], second["response"]["status"]) == (
        "status", "AND1", "IN_TRANSIT"
    )

    row = shipment(store)
    assert (row["tracking_id"], row["recipient_name"], row["city"]) == (
        "AND1", "Ferretería El Tornillo", "Córdoba"
    )
    assert (row["service"], row["packages"], row["weight_kg"]) == ("standard", 2, 82.9)
    assert (row["status"], row["estimated_delivery"]) == ("IN_TRANSIT", "2026-10-02")
    assert row["checked_at"]


def test_a_201_for_a_note_that_was_there_replaces_it_and_forgets_its_status(store):
    store.record("b1", "submit", [create(), status(state="DELIVERED")])

    store.record("b2", "submit", [create(tracking_id="AND2", localidad="Rosario")])

    row = shipment(store)
    assert (row["tracking_id"], row["city"]) == ("AND2", "Rosario")
    assert (row["status"], row["estimated_delivery"], row["checked_at"]) == (None, None, None)
    assert len(store.list_shipments()) == 1


def test_a_409_inserts_the_shipment_if_it_is_not_there(store):
    store.record("b1", "submit", [create(tracking_id="OLD", http_status=409)])

    assert shipment(store)["tracking_id"] == "OLD"


def test_a_409_keeps_the_data_we_have_and_a_different_tracking_id_is_taken_from_expreso(store):
    store.record("b1", "submit", [create(), status()])

    store.record("b2", "submit", [create(http_status=409, localidad="Other city")])  # same tracking
    kept = shipment(store)
    assert (kept["city"], kept["status"]) == ("Córdoba", "IN_TRANSIT")

    store.record("b3", "submit", [create(tracking_id="AND9", http_status=409, localidad="Other city")])
    moved = shipment(store)
    assert (moved["tracking_id"], moved["city"]) == ("AND9", "Córdoba")
    assert moved["status"] is None  # the status was the old tracking_id's


def test_a_status_updates_the_shipment_and_a_failed_check_leaves_it_as_it_was(store):
    store.record("b1", "submit", [create(), status()])

    store.record("b2", "refresh", [status(state="DELIVERED")])
    assert shipment(store)["status"] == "DELIVERED"

    broken = Call(
        action="status", result=failure(404, "not_found"), note_number="R-10000001", tracking_id="AND1"
    )
    store.record("b3", "refresh", [broken])
    assert shipment(store)["status"] == "DELIVERED"
    assert store.log(batch_id="b3")[0]["error"] == "not_found"


@pytest.mark.parametrize(
    "result",
    [
        call_result(422, {"error": "validation_error", "details": []}),
        failure(503, "service_unavailable", attempts=3),
        failure(None, "connection_error", attempts=3),
    ],
)
def test_a_create_that_did_not_work_only_goes_to_the_log(store, result):
    call = Call(action="create", result=result, note_number="R-10000001", request=payload())

    store.record("b1", "submit", [call])

    assert store.list_shipments() == []
    [entry] = store.log()
    assert (entry["http_status"], entry["attempts"]) == (result.http_status, result.attempts)
    assert entry["request"] == payload()
    assert entry["response"] == result.body


def test_the_provinces_call_has_no_note(store):
    store.record("b1", "submit", [Call(action="provinces", result=call_result(200, {"provinces": []}))])

    [entry] = store.log()
    assert (entry["action"], entry["note_number"], entry["request"]) == ("provinces", None, None)


def test_the_calls_of_a_record_are_written_all_or_none(store):
    broken = Call(  # a 201 whose request has no recipient: it cannot become a shipment
        action="create", result=call_result(201, {"tracking_id": "AND2"}), note_number="R-10000002",
        tracking_id="AND2", request={},
    )

    with pytest.raises(KeyError):
        store.record("b1", "submit", [create(), broken])

    assert store.log() == []
    assert store.list_shipments() == []


def test_shipments_are_listed_newest_first_and_can_be_filtered_by_status(store):
    store.record("b1", "submit", [create("R-10000001", "AND1"), status("R-10000001", "AND1")])
    store.record("b2", "submit", [create("R-10000002", "AND2"), status("R-10000002", "AND2", "EXCEPTION")])
    store.record("b3", "submit", [create("R-10000003", "AND3")])  # never checked

    assert [s["note_number"] for s in store.list_shipments()] == [
        "R-10000003", "R-10000002", "R-10000001"
    ]
    assert [s["note_number"] for s in store.list_shipments(statuses=["EXCEPTION"])] == ["R-10000002"]
    assert store.shipments_to_refresh() == [
        ("AND1", "R-10000001"), ("AND2", "R-10000002"), ("AND3", "R-10000003")
    ]


def test_the_log_can_be_read_by_batch_and_by_note(store):
    store.record("b1", "submit", [create("R-10000001", "AND1"), status("R-10000001", "AND1")])
    store.record("b2", "refresh", [status("R-10000001", "AND1")])
    store.record("b2", "refresh", [Call(action="status", result=status().result, note_number="R-10000009")])

    assert [e["action"] for e in store.log(batch_id="b1")] == ["create", "status"]
    assert {e["note_number"] for e in store.log(batch_id="b2")} == {"R-10000001", "R-10000009"}
    assert len(store.log(note_number="R-10000001")) == 3
    assert len(store.log(batch_id="b2", note_number="R-10000009")) == 1


def test_the_time_of_each_call_is_utc_and_comes_from_the_clock(tmp_path):
    clock = lambda: datetime(2026, 10, 1, 9, 30, 15, 123456, tzinfo=UTC)
    store = Store(tmp_path / "t.db", clock=clock)

    store.record("b1", "submit", [create(), status()])

    assert store.log()[0]["created_at"] == "2026-10-01T09:30:15.123+00:00"
    assert shipment(store)["checked_at"] == "2026-10-01T09:30:15.123+00:00"


def test_an_existing_database_is_opened_again_without_losing_its_data(tmp_path):
    path = tmp_path / "t.db"
    Store(path).record("b1", "submit", [create()])

    assert len(Store(path).list_shipments()) == 1


def test_a_database_with_the_old_structure_is_refused_with_a_clear_message(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, type TEXT)")

    with pytest.raises(RuntimeError, match="Delete the database file"):
        Store(path)

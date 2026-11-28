import pytest

from app.domain.outcomes import NoteOutcome
from app.domain.shipment_status import ExpresoShipmentStatus
from app.services.shipment_service import ShipmentService
from tests.fakes import FakeGateway, status_result
from tests.helpers import call_result, failure, raw_note


def make_service(store, gateway=None) -> tuple[ShipmentService, FakeGateway]:
    gateway = gateway or FakeGateway()
    return ShipmentService(gateway, store), gateway


def calls(store, batch_id):
    """(note, action, http status) of every call logged in a batch."""
    return [(e["note_number"], e["action"], e["http_status"]) for e in store.log(batch_id=batch_id)]


def outcomes(result) -> list[NoteOutcome]:
    return [r.outcome for r in result.results]


# --- a note that goes all the way ----------------------------------------------


def test_a_valid_note_creates_the_shipment_and_checks_its_status(store):
    service, gateway = make_service(store)

    result = service.submit([raw_note(nro_remito="R-10000001", servicio="URGENTE")])

    [note] = result.results
    assert (note.outcome, note.tracking_id, note.http_status) == (
        NoteOutcome.SENT, "AND-R-10000001", 201
    )
    assert calls(store, result.batch_id) == [
        (None, "provinces", 200), ("R-10000001", "create", 201), ("R-10000001", "status", 200),
    ]
    assert gateway.status_asked == ["AND-R-10000001"]

    _, create, status = store.log(batch_id=result.batch_id)
    assert create["tracking_id"] == "AND-R-10000001"
    assert (create["request"]["external_ref"], create["request"]["service"]) == ("R-10000001", "express")
    assert create["response"] == {"tracking_id": "AND-R-10000001", "external_ref": "R-10000001"}
    assert (create["attempts"], create["error"], create["operation"]) == (1, None, "submit")
    assert status["response"]["estimated_delivery"] == "2026-10-02"

    [shipment] = store.list_shipments()
    assert (shipment["note_number"], shipment["status"], shipment["service"]) == (
        "R-10000001", "IN_TRANSIT", "express"
    )


def test_every_submission_is_a_new_batch(store):
    service, _ = make_service(store)
    assert service.submit([raw_note()]).batch_id != service.submit([raw_note()]).batch_id


# --- notes that never reach Expreso: reported, not stored ----------------------------


def test_notes_that_are_not_sent_are_reported_and_leave_no_trace(store):
    service, gateway = make_service(store)

    result = service.submit(
        [
            raw_note(nro_remito="R-10000001", transportista="Cruz del Norte", bultos=0),
            raw_note(nro_remito="R-10000002", destinatario={"codigo_postal": ""}),
        ]
    )

    ignored, invalid = result.results
    assert ignored.outcome == NoteOutcome.IGNORED  # its data is not even checked
    assert invalid.outcome == NoteOutcome.INVALID
    assert [(e.field, e.code) for e in invalid.errors] == [("recipient.zip_code", "string_too_short")]
    assert store.log() == [] and store.list_shipments() == []
    assert (gateway.provinces_calls, gateway.payloads) == (0, [])  # nothing to send, nothing asked


def test_a_note_repeated_in_the_submission_is_sent_once(store):
    service, gateway = make_service(store)

    result = service.submit(
        [raw_note(nro_remito=n) for n in ("R-10000001", "R-10000002", "R-10000001")]
    )

    assert outcomes(result) == [NoteOutcome.SENT, NoteOutcome.SENT, NoteOutcome.DUPLICATE]
    assert [p["external_ref"] for p in gateway.payloads] == ["R-10000001", "R-10000002"]
    assert result.duplicates == 1


# --- what Expreso answers ----------------------------------------------------------


def test_a_409_is_a_shipment_that_already_exists_and_its_status_is_checked(store):
    gateway = FakeGateway()
    gateway.created["R-10000001"] = "AND-OLD"
    service, _ = make_service(store, gateway)

    result = service.submit([raw_note(nro_remito="R-10000001")])

    [note] = result.results
    assert (note.outcome, note.tracking_id, note.http_status) == (
        NoteOutcome.ALREADY_EXISTED, "AND-OLD", 409
    )
    assert calls(store, result.batch_id)[1:] == [("R-10000001", "create", 409), ("R-10000001", "status", 200)]
    assert store.list_shipments()[0]["tracking_id"] == "AND-OLD"


def test_a_422_rejects_the_note_with_the_fields_and_does_not_check_the_status(store):
    rejected = call_result(
        422,
        {"error": "validation_error",
         "details": [{"field": "recipient.zip_code", "message": "required"}]},
    )
    service, gateway = make_service(store, FakeGateway(create_overrides={"R-10000001": rejected}))

    result = service.submit([raw_note(nro_remito="R-10000001")])

    [note] = result.results
    assert (note.outcome, note.http_status, note.tracking_id) == (NoteOutcome.REJECTED, 422, None)
    assert [(e.field, e.code, e.message) for e in note.errors] == [
        ("recipient.zip_code", "rejected_by_expreso", "required")
    ]
    assert calls(store, result.batch_id)[1:] == [("R-10000001", "create", 422)]
    assert store.list_shipments() == [] and gateway.status_asked == []


@pytest.mark.parametrize(
    ("answer", "http_status", "attempts", "reason"),
    [
        (failure(503, "service_unavailable", attempts=3), 503, 3, "service_unavailable"),
        (failure(None, "connection_error", attempts=3), None, 3, "connection_error"),
        (failure(201, "unexpected_response"), 201, 1, "unexpected_response"),
    ],
)
def test_a_failed_create_is_reported_and_logged_and_nothing_is_stored(
    store, answer, http_status, attempts, reason
):
    service, gateway = make_service(store, FakeGateway(create_overrides={"R-10000001": answer}))

    result = service.submit([raw_note(nro_remito="R-10000001")])

    [note] = result.results
    assert (note.outcome, note.http_status, note.reason) == (NoteOutcome.FAILED, http_status, reason)
    entry = store.log(batch_id=result.batch_id)[1]
    assert (entry["http_status"], entry["attempts"], entry["error"]) == (http_status, attempts, reason)
    assert store.list_shipments() == [] and gateway.status_asked == []
    assert result.failed == 1


def test_a_province_that_cannot_be_mapped_is_rejected_without_calling_expreso(store):
    service, gateway = make_service(store)

    result = service.submit([raw_note(destinatario={"provincia": "Atlantis"})])

    [note] = result.results
    assert (note.outcome, note.http_status) == (NoteOutcome.REJECTED, None)
    assert [(e.field, e.code) for e in note.errors] == [("recipient.province", "unknown_province")]
    assert "Atlantis" in note.errors[0].message
    assert gateway.payloads == []
    assert [e["action"] for e in store.log()] == ["provinces"]


def test_a_failed_status_check_is_logged_and_the_shipment_stays_created(store):
    broken = failure(404, "not_found")
    service, _ = make_service(store, FakeGateway(status_overrides={"AND-R-10000001": broken}))

    result = service.submit([raw_note(nro_remito="R-10000001")])

    assert result.sent == 1
    assert calls(store, result.batch_id)[-1] == ("R-10000001", "status", 404)
    [shipment] = store.list_shipments()
    assert (shipment["tracking_id"], shipment["status"]) == ("AND-R-10000001", None)


# --- provinces ---------------------------------------------------------------------


def test_the_provinces_are_read_and_logged_once_per_submission(store):
    service, gateway = make_service(store)

    result = service.submit([raw_note(nro_remito=f"R-1000000{n}") for n in range(1, 4)])

    assert gateway.provinces_calls == 1
    assert [e["action"] for e in store.log(batch_id=result.batch_id)].count("provinces") == 1


def test_without_provinces_every_note_to_send_fails_and_it_is_not_asked_again(store):
    down = failure(None, "connection_error", attempts=3)
    service, gateway = make_service(store, FakeGateway(provinces=down))

    result = service.submit(
        [
            raw_note(nro_remito="R-10000001"),
            raw_note(nro_remito="R-10000002"),
            raw_note(nro_remito="R-10000003", transportista="Cruz del Norte"),
        ]
    )

    assert (result.failed, result.ignored, result.sent) == (2, 1, 0)
    assert all(r.reason == "provinces_unavailable: connection_error" for r in result.results[:2])
    assert gateway.provinces_calls == 1 and gateway.payloads == []
    assert calls(store, result.batch_id) == [(None, "provinces", None)]


# --- idempotency and interruptions ---------------------------------------------------


def test_submitting_the_same_notes_again_does_not_duplicate_the_shipments(store):
    service, gateway = make_service(store)
    notes = [raw_note(nro_remito="R-10000001"), raw_note(nro_remito="R-10000002")]

    first = service.submit(notes)
    second = service.submit(notes)

    assert (first.sent, first.already_existed) == (2, 0)
    assert (second.sent, second.already_existed) == (0, 2)
    assert len(gateway.created) == len(store.list_shipments()) == 2


def test_a_note_that_failed_is_created_when_the_export_is_submitted_again(store):
    gateway = FakeGateway(create_overrides={"R-10000001": failure(503, "service_unavailable", attempts=3)})
    service, _ = make_service(store, gateway)
    notes = [raw_note(nro_remito="R-10000001"), raw_note(nro_remito="R-10000002")]

    first = service.submit(notes)
    del gateway.create_overrides["R-10000001"]
    second = service.submit(notes)

    assert (first.failed, first.sent) == (1, 1)
    assert (second.sent, second.already_existed, second.failed) == (1, 1, 0)
    assert {s["note_number"] for s in store.list_shipments()} == {"R-10000001", "R-10000002"}


def test_a_submission_that_is_cut_short_keeps_what_it_did(store):
    boom = RuntimeError("the process died")
    service, _ = make_service(store, FakeGateway(create_overrides={"R-10000002": boom}))
    notes = [raw_note(nro_remito="R-10000001"), raw_note(nro_remito="R-10000002")]

    with pytest.raises(RuntimeError):
        service.submit(notes)

    assert [(e["note_number"], e["action"]) for e in store.log()] == [
        (None, "provinces"), ("R-10000001", "create"), ("R-10000001", "status"),
    ]
    assert [s["note_number"] for s in store.list_shipments()] == ["R-10000001"]


# --- refresh -------------------------------------------------------------------------


def test_refresh_updates_the_status_and_keeps_the_old_answer_in_the_log(store):
    service, gateway = make_service(store)
    submitted = service.submit([raw_note(nro_remito="R-10000001")])
    gateway.status_overrides["AND-R-10000001"] = status_result(
        "AND-R-10000001", ExpresoShipmentStatus.EXCEPTION
    )

    result = service.refresh()

    assert (result.checked, result.failed) == (1, 0)
    assert store.list_shipments()[0]["status"] == "EXCEPTION"
    history = [e["response"]["status"] for e in store.log(note_number="R-10000001") if e["action"] == "status"]
    assert history == ["IN_TRANSIT", "EXCEPTION"]
    assert {e["operation"] for e in store.log(batch_id=result.batch_id)} == {"refresh"}
    assert result.batch_id != submitted.batch_id


def test_refresh_logs_a_failed_check_and_goes_on(store):
    service, gateway = make_service(store)
    service.submit([raw_note(nro_remito="R-10000001"), raw_note(nro_remito="R-10000002")])
    gateway.status_overrides["AND-R-10000001"] = failure(404, "not_found")
    gateway.status_overrides["AND-R-10000002"] = status_result("AND-R-10000002", ExpresoShipmentStatus.DELIVERED)

    result = service.refresh()

    assert (result.checked, result.failed) == (1, 1)
    statuses = {s["note_number"]: s["status"] for s in store.list_shipments()}
    assert statuses == {"R-10000001": "IN_TRANSIT", "R-10000002": "DELIVERED"}


def test_refresh_with_no_shipments_does_nothing(store):
    result = make_service(store)[0].refresh()

    assert (result.checked, result.failed) == (0, 0)
    assert store.log() == []


# --- the sample export -----------------------------------------------------------------


def test_sample_export(sample_export, store):
    service, gateway = make_service(store)

    result = service.submit(sample_export)

    assert result.model_dump(exclude={"batch_id", "results"}) == {
        "received": 51, "ignored": 27, "invalid": 3, "duplicates": 1,
        "sent": 20, "already_existed": 0, "rejected": 0, "failed": 0,
    }
    assert len(gateway.payloads) == len(store.list_shipments()) == 20
    assert len(store.log()) == 1 + 20 + 20  # provinces, a create and a status each
    invalid = {
        r.note_number: (r.errors[0].field, r.errors[0].code)
        for r in result.results
        if r.outcome == NoteOutcome.INVALID
    }
    assert invalid == {
        "R-10000477": ("recipient.zip_code", "string_too_short"),
        "R-10000516": ("recipient.street", "string_too_short"),
        "R-10000541": ("packages", "greater_than_equal"),
    }

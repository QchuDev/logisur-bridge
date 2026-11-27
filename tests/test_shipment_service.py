import pytest

from app.domain.delivery_note import DeliveryNoteInput
from app.domain.dto import (
    ErrorResponse,
    ExpresoShipmentStatus,
    FieldError,
    ValidationErrorResponse,
)
from app.domain.event import EventType
from app.services.ports import ShipmentGateway
from app.services.shipment_service import ShipmentService
from tests.fakes import FakeGateway
from tests.helpers import api_result, make_input


def make_service(events, gateway=None) -> tuple[ShipmentService, FakeGateway]:
    gateway = gateway or FakeGateway()
    return ShipmentService(gateway, events), gateway


def log(events, result):
    return events.list_by_batch(result.batch_id)


def types(events, result) -> list[tuple[str | None, EventType]]:
    return [(e.note_number, e.type) for e in log(events, result)]


def test_the_fake_is_a_gateway():
    assert isinstance(FakeGateway(), ShipmentGateway)


# --- a note that goes all the way ----------------------------------------------


def test_a_valid_note_creates_the_shipment_and_checks_its_status(events):
    service, gateway = make_service(events)

    result = service.submit([make_input(nro_remito="R-10000001")])

    assert types(events, result) == [
        ("R-10000001", EventType.SENT),
        ("R-10000001", EventType.STATUS_CHECKED),
        (None, EventType.BATCH_FINISHED),
    ]
    assert gateway.status_asked == ["AND-R-10000001"]


def test_the_sent_event_keeps_the_request_and_the_answer_of_expreso(events):
    service, _ = make_service(events)

    result = service.submit([make_input(nro_remito="R-10000001", servicio="URGENTE")])

    sent = log(events, result)[0]
    assert sent.tracking_id == "AND-R-10000001"
    assert sent.detail["http_status"] == 201
    assert sent.detail["attempts"] == 1
    assert sent.detail["request"]["external_ref"] == "R-10000001"
    assert sent.detail["request"]["service"] == "express"
    assert sent.detail["response"] == {"tracking_id": "AND-R-10000001", "external_ref": "R-10000001"}
    assert sent.detail["error"] is None


def test_the_status_event_carries_the_status_and_the_tracking_id(events):
    service, _ = make_service(events)

    result = service.submit([make_input(nro_remito="R-10000001")])

    checked = log(events, result)[1]
    assert checked.type == EventType.STATUS_CHECKED
    assert checked.tracking_id == "AND-R-10000001"
    assert checked.shipment_status == ExpresoShipmentStatus.IN_TRANSIT
    assert checked.detail["response"]["estimated_delivery"] == "2026-10-02"


def test_the_batch_is_closed_with_its_counts(events):
    service, _ = make_service(events)

    result = service.submit(
        [make_input(nro_remito="R-10000001"), make_input(nro_remito="R-10000002", bultos=0)]
    )

    assert events.is_finished(result.batch_id)
    last = log(events, result)[-1]
    assert last.type == EventType.BATCH_FINISHED
    assert last.detail == {
        "operation": "submit",
        "counts": {"SENT": 1, "STATUS_CHECKED": 1, "INVALID": 1},
    }


def test_every_submission_is_a_new_batch(events):
    service, _ = make_service(events)
    first = service.submit([make_input()])
    second = service.submit([make_input()])
    assert first.batch_id != second.batch_id


# --- notes that are not sent -----------------------------------------------------


def test_a_note_of_another_carrier_is_ignored_and_not_validated(events):
    service, gateway = make_service(events)

    result = service.submit([make_input(transportista="Cruz del Norte", bultos=0)])

    [ignored, _] = log(events, result)
    assert ignored.type == EventType.IGNORED
    assert ignored.detail == {"carrier": "Cruz del Norte"}
    assert gateway.payloads == []


def test_an_invalid_note_keeps_the_reasons_and_the_raw_note_and_is_not_sent(events):
    service, gateway = make_service(events)

    result = service.submit(
        [make_input(nro_remito="R-10000003", destinatario={"codigo_postal": ""})]
    )

    invalid = log(events, result)[0]
    assert invalid.type == EventType.INVALID
    assert invalid.detail["errors"] == [
        {"field": "recipient.zip_code", "message": "String should have at least 1 character"}
    ]
    assert invalid.detail["raw"]["nro_remito"] == "R-10000003"
    assert invalid.detail["raw"]["destinatario"]["codigo_postal"] == ""
    assert gateway.payloads == []


def test_a_note_repeated_in_the_submission_is_sent_once(events):
    service, gateway = make_service(events)

    result = service.submit(
        [
            make_input(nro_remito="R-10000001"),
            make_input(nro_remito="R-10000002"),
            make_input(nro_remito="R-10000001"),
        ]
    )

    duplicate = next(e for e in log(events, result) if e.type == EventType.DUPLICATE)
    assert duplicate.note_number == "R-10000001"
    assert duplicate.detail == {"first_position": 0}
    assert [p["external_ref"] for p in gateway.payloads] == ["R-10000001", "R-10000002"]
    assert result.duplicates == 1


# --- what Expreso answers ----------------------------------------------------------


def test_a_409_is_a_shipment_that_already_exists_and_its_status_is_checked(events):
    gateway = FakeGateway()
    gateway.created["R-10000001"] = "AND-OLD"
    service, _ = make_service(events, gateway)

    result = service.submit([make_input(nro_remito="R-10000001")])

    [existed, checked, _] = log(events, result)
    assert (existed.type, existed.tracking_id) == (EventType.ALREADY_EXISTED, "AND-OLD")
    assert existed.detail["http_status"] == 409
    assert (checked.type, checked.tracking_id) == (EventType.STATUS_CHECKED, "AND-OLD")
    assert (result.sent, result.already_existed) == (0, 1)


def test_a_422_rejects_the_note_with_the_reasons_and_does_not_check_the_status(events):
    rejected = api_result(
        ValidationErrorResponse(
            error="validation_error",
            details=[FieldError(field="recipient.zip_code", message="required")],
        ),
        http_status=422,
        raw={"error": "validation_error"},
    )
    service, gateway = make_service(events, FakeGateway(create_overrides={"R-10000001": rejected}))

    result = service.submit([make_input(nro_remito="R-10000001")])

    [event, _] = log(events, result)
    assert event.type == EventType.REJECTED
    assert event.tracking_id is None
    assert event.detail["http_status"] == 422
    assert event.detail["error"] == "recipient.zip_code: required"
    assert event.detail["request"]["external_ref"] == "R-10000001"
    assert gateway.status_asked == []


def test_a_server_error_after_the_retries_is_a_failure_and_the_status_is_not_checked(events):
    failed = api_result(
        ErrorResponse(error="service_unavailable"),
        http_status=503, attempts=3, raw={"error": "service_unavailable"},
    )
    service, gateway = make_service(events, FakeGateway(create_overrides={"R-10000001": failed}))

    result = service.submit([make_input(nro_remito="R-10000001")])

    event = log(events, result)[0]
    assert event.type == EventType.FAILED
    assert event.detail["error"] == "service_unavailable"
    assert (event.detail["http_status"], event.detail["attempts"]) == (503, 3)
    assert gateway.status_asked == []
    assert result.failed == 1


def test_no_response_at_all_is_a_failure_without_http_status(events):
    down = api_result(ErrorResponse(error="connection_error"), http_status=None, attempts=3)
    service, _ = make_service(events, FakeGateway(create_overrides={"R-10000001": down}))

    result = service.submit([make_input(nro_remito="R-10000001")])

    event = log(events, result)[0]
    assert event.type == EventType.FAILED
    assert (event.detail["http_status"], event.detail["response"]) == (None, None)


def test_a_province_that_cannot_be_mapped_is_rejected_without_calling_expreso(events):
    service, gateway = make_service(events)

    result = service.submit([make_input(destinatario={"provincia": "Atlantis"})])

    event = log(events, result)[0]
    assert event.type == EventType.REJECTED
    assert "Atlantis" in event.detail["error"]
    assert (event.detail["http_status"], event.detail["attempts"]) == (None, 0)
    assert gateway.payloads == []


def test_a_failed_status_check_is_recorded_and_the_shipment_stays_sent(events):
    not_found = api_result(ErrorResponse(error="not_found"), http_status=404, raw={"error": "not_found"})
    service, _ = make_service(
        events, FakeGateway(status_overrides={"AND-R-10000001": not_found})
    )

    result = service.submit([make_input(nro_remito="R-10000001")])

    [sent, check, _] = log(events, result)
    assert sent.type == EventType.SENT
    assert check.type == EventType.STATUS_CHECK_FAILED
    assert check.tracking_id == "AND-R-10000001"
    assert check.shipment_status is None
    assert (check.detail["http_status"], check.detail["error"]) == (404, "not_found")
    assert result.sent == 1


# --- provinces ---------------------------------------------------------------------


def test_the_provinces_are_read_once_per_submission(events):
    service, gateway = make_service(events)
    service.submit([make_input(nro_remito=f"R-1000000{n}") for n in range(1, 4)])
    assert gateway.provinces_calls == 1


def test_the_provinces_are_not_read_if_there_is_nothing_to_send(events):
    service, gateway = make_service(events)
    service.submit([make_input(transportista="Cruz del Norte"), make_input(bultos=0)])
    assert gateway.provinces_calls == 0


def test_without_provinces_every_note_to_send_fails_and_the_batch_still_closes(events):
    down = api_result(ErrorResponse(error="connection_error"), http_status=None, attempts=3)
    service, gateway = make_service(events, FakeGateway(provinces=down))

    result = service.submit(
        [
            make_input(nro_remito="R-10000001"),
            make_input(nro_remito="R-10000002"),
            make_input(nro_remito="R-10000003", transportista="Cruz del Norte"),
        ]
    )

    assert (result.failed, result.ignored, result.sent) == (2, 1, 0)
    failed = [e for e in log(events, result) if e.type == EventType.FAILED]
    assert all("provinces_unavailable: connection_error" in e.detail["error"] for e in failed)
    assert gateway.provinces_calls == 1  # the failure is remembered, not retried per note
    assert gateway.payloads == []
    assert events.is_finished(result.batch_id)


# --- idempotency and interruptions ---------------------------------------------------


def test_submitting_the_same_notes_again_does_not_duplicate_the_shipments(events):
    service, gateway = make_service(events)
    notes = [make_input(nro_remito="R-10000001"), make_input(nro_remito="R-10000002")]

    first = service.submit(notes)
    second = service.submit(notes)

    assert (first.sent, first.already_existed) == (2, 0)
    assert (second.sent, second.already_existed) == (0, 2)
    assert len(gateway.created) == 2
    tracking = {e.tracking_id for e in log(events, second) if e.type == EventType.ALREADY_EXISTED}
    assert tracking == {"AND-R-10000001", "AND-R-10000002"}


def test_a_note_that_failed_is_created_when_the_export_is_submitted_again(events):
    failed = api_result(ErrorResponse(error="service_unavailable"), http_status=503, attempts=3)
    gateway = FakeGateway(create_overrides={"R-10000001": failed})
    service, _ = make_service(events, gateway)
    notes = [make_input(nro_remito="R-10000001"), make_input(nro_remito="R-10000002")]

    first = service.submit(notes)
    del gateway.create_overrides["R-10000001"]
    second = service.submit(notes)

    assert (first.failed, first.sent) == (1, 1)
    assert (second.sent, second.already_existed, second.failed) == (1, 1, 0)


def test_a_submission_that_is_cut_short_keeps_what_it_did_and_stays_open(events):
    boom = RuntimeError("the process died")
    service, _ = make_service(events, FakeGateway(create_overrides={"R-10000002": boom}))
    notes = [make_input(nro_remito="R-10000001"), make_input(nro_remito="R-10000002")]

    with pytest.raises(RuntimeError):
        service.submit(notes)

    # The batch id is not returned, so look for the only batch there is.
    batch_id = _only_batch(events)
    assert [(e.note_number, e.type) for e in events.list_by_batch(batch_id)] == [
        ("R-10000001", EventType.SENT),
        ("R-10000001", EventType.STATUS_CHECKED),
    ]
    assert not events.is_finished(batch_id)


def _only_batch(events) -> str:
    with events._connection() as conn:
        [(batch_id,)] = conn.execute("SELECT DISTINCT batch_id FROM events").fetchall()
    return batch_id


# --- the sample export -----------------------------------------------------------------


def test_sample_export_result(sample_export, events):
    service, gateway = make_service(events)
    inputs = [DeliveryNoteInput.model_validate(raw) for raw in sample_export]

    result = service.submit(inputs)

    assert result.model_dump(exclude={"batch_id"}) == {
        "received": 51, "ignored": 27, "invalid": 3, "duplicates": 1,
        "sent": 20, "already_existed": 0, "rejected": 0, "failed": 0,
    }
    assert events.counts(result.batch_id) == {
        "IGNORED": 27, "INVALID": 3, "DUPLICATE": 1, "SENT": 20, "STATUS_CHECKED": 20,
    }
    assert len(log(events, result)) == 51 + 20 + 1  # a note each, a status each, the closing
    assert len(gateway.payloads) == 20


def test_sample_export_invalid_notes_and_their_reasons(sample_export, events):
    service, _ = make_service(events)
    inputs = [DeliveryNoteInput.model_validate(raw) for raw in sample_export]

    result = service.submit(inputs)

    invalid = {
        e.note_number: e.detail["errors"][0]["field"]
        for e in log(events, result)
        if e.type == EventType.INVALID
    }
    assert invalid == {
        "R-10000477": "recipient.zip_code",
        "R-10000516": "recipient.street",
        "R-10000541": "packages",
    }

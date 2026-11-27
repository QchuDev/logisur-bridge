import pytest

from app.domain.dto import (
    DuplicateShipmentResponse,
    ErrorResponse,
    FieldError,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ValidationErrorResponse,
)
from app.domain.event import EventType
from app.exceptions import (
    BatchAlreadyFinishedError,
    BatchNotFoundError,
    ExpresoUnavailableError,
)
from app.services.dispatch_service import DispatchService
from tests.helpers import PROVINCES, api_result, make_note


class FakeExpresoClient:
    """Answers each external_ref with the response given for it, and records the calls."""

    def __init__(self, responses: dict):
        self.responses = responses
        self.provinces_calls = 0
        self.payloads: list[dict] = []

    def get_provinces(self):
        self.provinces_calls += 1
        return api_result(ProvincesResponse(provinces=PROVINCES))

    def create_shipment(self, payload: dict):
        self.payloads.append(payload)
        return api_result(self.responses[payload["external_ref"]])


def created(ref: str) -> ShipmentCreatedResponse:
    return ShipmentCreatedResponse(tracking_id=f"AND-{ref}", external_ref=ref)


def row(repository, note_number: str):
    with repository._connect() as conn:
        return conn.execute(
            "SELECT status, tracking_id, attempts, last_error FROM delivery_notes "
            "WHERE note_number = ?",
            (note_number,),
        ).fetchone()


def make_service(repository, events, client) -> DispatchService:
    return DispatchService(repository, client, events)


def dispatch_events(events, batch_id):
    """Events of the dispatch only: skips the one the batch fixture starts with."""
    return [e for e in events.list_by_batch(batch_id) if e.note_number != "R-00000000"]


def test_sends_pending_notes_and_marks_them_sent(repository, events, batch_id):
    repository.add(make_note(nro_remito="R-10000001"))
    client = FakeExpresoClient({"R-10000001": created("R-10000001")})

    result = make_service(repository, events, client).dispatch(batch_id)

    assert result.model_dump(exclude={"batch_id"}) == {
        "pending": 1, "sent": 1, "already_existed": 0, "rejected": 0, "failed": 0,
    }
    assert row(repository, "R-10000001") == ("SENT", "AND-R-10000001", 1, None)


def test_duplicate_response_counts_as_sent_and_keeps_the_tracking_id(
    repository, events, batch_id
):
    repository.add(make_note())
    client = FakeExpresoClient(
        {"R-10000001": DuplicateShipmentResponse(error="duplicate", tracking_id="AND-OLD")}
    )

    result = make_service(repository, events, client).dispatch(batch_id)

    assert (result.sent, result.already_existed) == (1, 1)
    assert row(repository, "R-10000001")[:2] == ("SENT", "AND-OLD")


def test_validation_error_rejects_the_note_with_the_reason(repository, events, batch_id):
    repository.add(make_note())
    client = FakeExpresoClient(
        {
            "R-10000001": ValidationErrorResponse(
                error="validation_error",
                details=[FieldError(field="recipient.zip_code", message="required")],
            )
        }
    )

    result = make_service(repository, events, client).dispatch(batch_id)

    assert result.rejected == 1
    assert row(repository, "R-10000001") == (
        "REJECTED", None, 1, "recipient.zip_code: required",
    )


def test_server_error_leaves_the_note_pending_for_the_next_run(repository, events, batch_id):
    repository.add(make_note())
    client = FakeExpresoClient({"R-10000001": ErrorResponse(error="service_unavailable")})

    result = make_service(repository, events, client).dispatch(batch_id)

    assert result.failed == 1
    assert row(repository, "R-10000001") == ("PENDING", None, 1, "service_unavailable")
    assert len(repository.get_pending()) == 1


def test_unknown_province_is_rejected_without_calling_the_api(repository, events, batch_id):
    repository.add(make_note(destinatario={"provincia": "Atlantis"}))
    client = FakeExpresoClient({})

    result = make_service(repository, events, client).dispatch(batch_id)

    assert result.rejected == 1
    assert client.payloads == []
    assert "Atlantis" in row(repository, "R-10000001")[3]


def test_a_failed_note_is_retried_in_the_next_batch(repository, events, batch_id):
    repository.add(make_note())
    client = FakeExpresoClient({"R-10000001": ErrorResponse(error="service_unavailable")})
    service = make_service(repository, events, client)
    service.dispatch(batch_id)

    events.add("batch-2", EventType.STORED, "R-00000000")
    client.responses["R-10000001"] = created("R-10000001")
    result = service.dispatch("batch-2")

    assert result.sent == 1
    assert row(repository, "R-10000001") == ("SENT", "AND-R-10000001", 2, None)


def test_nothing_pending_does_not_call_the_api(repository, events, batch_id):
    client = FakeExpresoClient({})
    result = make_service(repository, events, client).dispatch(batch_id)
    assert result.pending == 0
    assert client.provinces_calls == 0


def test_provinces_are_read_once_per_run(repository, events, batch_id):
    for n in range(1, 4):
        repository.add(make_note(nro_remito=f"R-1000000{n}"))
    client = FakeExpresoClient({f"R-1000000{n}": created(f"R-1000000{n}") for n in range(1, 4)})

    make_service(repository, events, client).dispatch(batch_id)

    assert client.provinces_calls == 1


@pytest.mark.parametrize(
    ("service_name", "expected"), [("NORMAL", "standard"), ("URGENTE", "express")]
)
def test_service_is_mapped_in_the_payload_sent(
    repository, events, batch_id, service_name, expected
):
    repository.add(make_note(servicio=service_name))
    client = FakeExpresoClient({"R-10000001": created("R-10000001")})

    make_service(repository, events, client).dispatch(batch_id)

    assert client.payloads[0]["service"] == expected


# --- events and the batch ---------------------------------------------------


def test_records_one_event_per_note_with_its_result(repository, events, batch_id):
    for n in range(1, 5):
        repository.add(make_note(nro_remito=f"R-1000000{n}"))
    client = FakeExpresoClient(
        {
            "R-10000001": created("R-10000001"),
            "R-10000002": DuplicateShipmentResponse(error="duplicate", tracking_id="AND-OLD"),
            "R-10000003": ValidationErrorResponse(
                error="validation_error",
                details=[FieldError(field="packages", message="integer >= 1")],
            ),
            "R-10000004": ErrorResponse(error="service_unavailable"),
        }
    )

    make_service(repository, events, client).dispatch(batch_id)

    recorded = [(e.note_number, e.type, e.detail) for e in dispatch_events(events, batch_id)
                if e.type != EventType.BATCH_FINISHED]
    assert recorded == [
        ("R-10000001", EventType.SENT, {"tracking_id": "AND-R-10000001"}),
        ("R-10000002", EventType.ALREADY_EXISTED, {"tracking_id": "AND-OLD"}),
        ("R-10000003", EventType.REJECTED,
         {"errors": [{"field": "packages", "message": "integer >= 1"}]}),
        ("R-10000004", EventType.FAILED, {"error": "service_unavailable", "message": None}),
    ]


def test_the_dispatch_closes_the_batch_with_its_counts(repository, events, batch_id):
    repository.add(make_note())
    client = FakeExpresoClient({"R-10000001": created("R-10000001")})
    assert not events.is_finished(batch_id)

    make_service(repository, events, client).dispatch(batch_id)

    assert events.is_finished(batch_id)
    last = events.list_by_batch(batch_id)[-1]
    assert last.type == EventType.BATCH_FINISHED
    assert last.note_number is None
    assert last.detail == {"STORED": 1, "SENT": 1}


def test_a_batch_with_nothing_to_send_is_closed_too(repository, events, batch_id):
    make_service(repository, events, FakeExpresoClient({})).dispatch(batch_id)
    assert events.is_finished(batch_id)


def test_an_unknown_batch_is_refused(repository, events):
    with pytest.raises(BatchNotFoundError):
        make_service(repository, events, FakeExpresoClient({})).dispatch("nope")


def test_a_finished_batch_cannot_be_dispatched_again(repository, events, batch_id):
    service = make_service(repository, events, FakeExpresoClient({}))
    service.dispatch(batch_id)

    with pytest.raises(BatchAlreadyFinishedError):
        service.dispatch(batch_id)


def test_the_batch_stays_open_if_expreso_cannot_be_reached(repository, events, batch_id):
    class Down(FakeExpresoClient):
        def get_provinces(self):
            return api_result(ErrorResponse(error="connection_error"), http_status=None, attempts=3)

    repository.add(make_note())

    with pytest.raises(ExpresoUnavailableError):
        make_service(repository, events, Down({})).dispatch(batch_id)

    assert not events.is_finished(batch_id)
    assert len(repository.get_pending()) == 1

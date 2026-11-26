import pytest

from app.domain.dto import (
    DuplicateShipmentResponse,
    ErrorResponse,
    FieldError,
    ShipmentCreatedResponse,
    ValidationErrorResponse,
)
from app.services.dispatch_service import DispatchService
from tests.helpers import PROVINCES, make_note


class FakeExpresoClient:
    """Answers each external_ref with the response given for it, and records the calls."""

    def __init__(self, responses: dict):
        self.responses = responses
        self.provinces_calls = 0
        self.payloads: list[dict] = []

    def get_provinces(self) -> list[str]:
        self.provinces_calls += 1
        return PROVINCES

    def create_shipment(self, payload: dict):
        self.payloads.append(payload)
        return self.responses[payload["external_ref"]]


def created(ref: str) -> ShipmentCreatedResponse:
    return ShipmentCreatedResponse(tracking_id=f"AND-{ref}", external_ref=ref)


def row(repository, note_number: str):
    with repository._connect() as conn:
        return conn.execute(
            "SELECT status, tracking_id, attempts, last_error FROM delivery_notes "
            "WHERE note_number = ?",
            (note_number,),
        ).fetchone()


def test_sends_pending_notes_and_marks_them_sent(repository):
    repository.add(make_note(nro_remito="R-10000001"))
    client = FakeExpresoClient({"R-10000001": created("R-10000001")})

    result = DispatchService(repository, client).dispatch()

    assert result.model_dump() == {
        "pending": 1, "sent": 1, "already_existed": 0, "rejected": 0, "failed": 0,
    }
    assert row(repository, "R-10000001") == ("SENT", "AND-R-10000001", 1, None)


def test_duplicate_response_counts_as_sent_and_keeps_the_tracking_id(repository):
    repository.add(make_note())
    client = FakeExpresoClient(
        {"R-10000001": DuplicateShipmentResponse(error="duplicate", tracking_id="AND-OLD")}
    )

    result = DispatchService(repository, client).dispatch()

    assert (result.sent, result.already_existed) == (1, 1)
    assert row(repository, "R-10000001")[:2] == ("SENT", "AND-OLD")


def test_validation_error_rejects_the_note_with_the_reason(repository):
    repository.add(make_note())
    client = FakeExpresoClient(
        {
            "R-10000001": ValidationErrorResponse(
                error="validation_error",
                details=[FieldError(field="recipient.zip_code", message="required")],
            )
        }
    )

    result = DispatchService(repository, client).dispatch()

    assert result.rejected == 1
    assert row(repository, "R-10000001") == (
        "REJECTED", None, 1, "recipient.zip_code: required",
    )


def test_server_error_leaves_the_note_pending_for_the_next_run(repository):
    repository.add(make_note())
    client = FakeExpresoClient({"R-10000001": ErrorResponse(error="service_unavailable")})

    result = DispatchService(repository, client).dispatch()

    assert result.failed == 1
    assert row(repository, "R-10000001") == ("PENDING", None, 1, "service_unavailable")
    assert len(repository.get_pending()) == 1


def test_unknown_province_is_rejected_without_calling_the_api(repository):
    repository.add(make_note(destinatario={"provincia": "Atlantis"}))
    client = FakeExpresoClient({})

    result = DispatchService(repository, client).dispatch()

    assert result.rejected == 1
    assert client.payloads == []
    assert "Atlantis" in row(repository, "R-10000001")[3]


def test_running_dispatch_again_sends_nothing_that_is_already_sent(repository):
    repository.add(make_note())
    client = FakeExpresoClient({"R-10000001": created("R-10000001")})
    service = DispatchService(repository, client)

    service.dispatch()
    second = service.dispatch()

    assert second.pending == 0
    assert len(client.payloads) == 1


def test_a_failed_note_is_retried_on_the_next_run(repository):
    repository.add(make_note())
    client = FakeExpresoClient({"R-10000001": ErrorResponse(error="service_unavailable")})
    service = DispatchService(repository, client)
    service.dispatch()

    client.responses["R-10000001"] = created("R-10000001")
    result = service.dispatch()

    assert result.sent == 1
    assert row(repository, "R-10000001") == ("SENT", "AND-R-10000001", 2, None)


def test_nothing_pending_does_not_call_the_api(repository):
    client = FakeExpresoClient({})
    result = DispatchService(repository, client).dispatch()
    assert result.pending == 0
    assert client.provinces_calls == 0


def test_provinces_are_read_once_per_run(repository):
    for n in range(1, 4):
        repository.add(make_note(nro_remito=f"R-1000000{n}"))
    client = FakeExpresoClient({f"R-1000000{n}": created(f"R-1000000{n}") for n in range(1, 4)})

    DispatchService(repository, client).dispatch()

    assert client.provinces_calls == 1


@pytest.mark.parametrize(("service_name", "expected"), [("NORMAL", "standard"), ("URGENTE", "express")])
def test_service_is_mapped_in_the_payload_sent(repository, service_name, expected):
    repository.add(make_note(servicio=service_name))
    client = FakeExpresoClient({"R-10000001": created("R-10000001")})

    DispatchService(repository, client).dispatch()

    assert client.payloads[0]["service"] == expected

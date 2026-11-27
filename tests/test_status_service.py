from datetime import date

from app.domain.dto import ErrorResponse, ExpresoShipmentStatus, ShipmentStatusResponse
from app.services.status_service import StatusService
from tests.helpers import api_result, make_note


class FakeExpresoClient:
    def __init__(self, answers: dict):
        self.answers = answers
        self.asked: list[str] = []

    def get_shipment_status(self, tracking_id: str):
        self.asked.append(tracking_id)
        return api_result(self.answers[tracking_id])


def in_transit(tracking_id: str) -> ShipmentStatusResponse:
    return ShipmentStatusResponse(
        tracking_id=tracking_id,
        external_ref="R-X",
        status=ExpresoShipmentStatus.IN_TRANSIT,
        estimated_delivery=date(2026, 10, 2),
    )


def test_returns_the_state_of_every_sent_note(repository):
    repository.add(make_note(nro_remito="R-10000001"))
    repository.add(make_note(nro_remito="R-10000002"))
    repository.mark_sent("R-10000001", "AND1")
    repository.mark_sent("R-10000002", "AND2")
    client = FakeExpresoClient({"AND1": in_transit("AND1"), "AND2": in_transit("AND2")})

    states = StatusService(repository, client).list_states()

    assert [(s.note_number, s.tracking_id, s.status) for s in states] == [
        ("R-10000001", "AND1", ExpresoShipmentStatus.IN_TRANSIT),
        ("R-10000002", "AND2", ExpresoShipmentStatus.IN_TRANSIT),
    ]
    assert states[0].estimated_delivery == date(2026, 10, 2)
    assert states[0].error is None


def test_only_sent_notes_are_asked_about(repository):
    repository.add(make_note(nro_remito="R-10000001"))  # pending
    repository.add(make_note(nro_remito="R-10000002"))
    repository.add(make_note(nro_remito="R-10000003"))
    repository.mark_sent("R-10000002", "AND2")
    repository.mark_rejected("R-10000003", "bad")
    client = FakeExpresoClient({"AND2": in_transit("AND2")})

    states = StatusService(repository, client).list_states()

    assert client.asked == ["AND2"]
    assert [s.note_number for s in states] == ["R-10000002"]


def test_a_note_expreso_cannot_answer_carries_the_error_and_the_others_still_come(repository):
    repository.add(make_note(nro_remito="R-10000001"))
    repository.add(make_note(nro_remito="R-10000002"))
    repository.mark_sent("R-10000001", "AND1")
    repository.mark_sent("R-10000002", "AND2")
    client = FakeExpresoClient(
        {"AND1": ErrorResponse(error="service_unavailable"), "AND2": in_transit("AND2")}
    )

    states = StatusService(repository, client).list_states()

    assert (states[0].status, states[0].error) == (None, "service_unavailable")
    assert (states[1].status, states[1].error) == (ExpresoShipmentStatus.IN_TRANSIT, None)


def test_no_sent_notes_means_an_empty_list(repository):
    repository.add(make_note())
    assert StatusService(repository, FakeExpresoClient({})).list_states() == []

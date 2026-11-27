import pytest
from pydantic import ValidationError

from app.domain.dto import ExpresoShipmentStatus, FieldError
from app.domain.event import (
    ApiCallDetail,
    BatchFinishedDetail,
    DuplicateDetail,
    EventType,
    IgnoredDetail,
    InvalidDetail,
    NewEvent,
)

CALL = ApiCallDetail(http_status=201, attempts=1)


def test_every_event_type_has_a_detail_format_except_the_legacy_one():
    from app.domain.event import DETAIL_MODELS

    assert set(EventType) - set(DETAIL_MODELS) == {EventType.STORED}


@pytest.mark.parametrize(
    "event",
    [
        NewEvent(type=EventType.IGNORED, detail=IgnoredDetail(carrier="Cruz del Norte"),
                 note_number="R-1"),
        NewEvent(type=EventType.INVALID,
                 detail=InvalidDetail(errors=[FieldError(field="packages", message="x")], raw={}),
                 note_number="R-1"),
        NewEvent(type=EventType.DUPLICATE, detail=DuplicateDetail(first_position=0),
                 note_number="R-1"),
        NewEvent(type=EventType.SENT, detail=CALL, note_number="R-1", tracking_id="AND1"),
        NewEvent(type=EventType.ALREADY_EXISTED, detail=CALL, note_number="R-1",
                 tracking_id="AND1"),
        NewEvent(type=EventType.REJECTED, detail=ApiCallDetail(error="unknown province"),
                 note_number="R-1"),
        NewEvent(type=EventType.FAILED, detail=ApiCallDetail(attempts=3), note_number="R-1"),
        NewEvent(type=EventType.STATUS_CHECKED, detail=CALL, tracking_id="AND1",
                 shipment_status=ExpresoShipmentStatus.DELIVERED),
        NewEvent(type=EventType.STATUS_CHECK_FAILED, detail=ApiCallDetail(http_status=404),
                 tracking_id="AND1"),
        NewEvent(type=EventType.BATCH_FINISHED,
                 detail=BatchFinishedDetail(operation="submit", counts={})),
    ],
)
def test_valid_events_are_accepted(event):
    assert event.type in EventType


def test_detail_must_match_the_type():
    with pytest.raises(ValidationError, match="needs a detail"):
        NewEvent(type=EventType.IGNORED, detail=CALL)


def test_legacy_type_cannot_be_created_with_the_new_model():
    with pytest.raises(ValidationError):
        NewEvent(type=EventType.STORED, detail=CALL)


@pytest.mark.parametrize(
    "type_",
    [EventType.SENT, EventType.ALREADY_EXISTED, EventType.STATUS_CHECK_FAILED],
)
def test_events_about_a_known_shipment_need_the_tracking_id(type_):
    with pytest.raises(ValidationError, match="tracking_id"):
        NewEvent(type=type_, detail=CALL, note_number="R-1")


def test_status_checked_needs_tracking_id_and_status():
    with pytest.raises(ValidationError, match="tracking_id"):
        NewEvent(type=EventType.STATUS_CHECKED, detail=CALL,
                 shipment_status=ExpresoShipmentStatus.CREATED)
    with pytest.raises(ValidationError, match="shipment_status"):
        NewEvent(type=EventType.STATUS_CHECKED, detail=CALL, tracking_id="AND1")


def test_only_status_checked_carries_a_shipment_status():
    with pytest.raises(ValidationError, match="only STATUS_CHECKED"):
        NewEvent(type=EventType.SENT, detail=CALL, tracking_id="AND1",
                 shipment_status=ExpresoShipmentStatus.CREATED)


def test_batch_finished_belongs_to_no_note_and_no_shipment():
    detail = BatchFinishedDetail(operation="submit", counts={})
    with pytest.raises(ValidationError, match="BATCH_FINISHED"):
        NewEvent(type=EventType.BATCH_FINISHED, detail=detail, note_number="R-1")
    with pytest.raises(ValidationError, match="BATCH_FINISHED"):
        NewEvent(type=EventType.BATCH_FINISHED, detail=detail, tracking_id="AND1")


def test_batch_finished_operation_is_submit_or_refresh():
    with pytest.raises(ValidationError):
        BatchFinishedDetail(operation="other", counts={})

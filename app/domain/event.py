"""Events: the record of everything that happens.

An event is a fact. Events are only appended, never changed. The columns that
are queried (`type`, `note_number`, `tracking_id`, `shipment_status`) are fields
of the event; everything else goes in `detail`, whose format depends on the type.
"""
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, model_validator

from app.domain.shipment_status import ExpresoShipmentStatus


class FieldError(BaseModel):
    """One thing wrong with a note: the field, a stable code and a human message.

    The code is what a program should read. For a field that breaks a rule it is the
    type of the validation error (`missing`, `greater_than_equal`, `string_too_short`...).
    """

    field: str
    code: str
    message: str


class EventType(StrEnum):
    # What happened to each note before calling Expreso
    IGNORED = "IGNORED"  # not Expreso Andino
    INVALID = "INVALID"  # Expreso Andino but breaks a business rule
    DUPLICATE = "DUPLICATE"  # repeated inside the same submission
    # What Expreso answered when creating the shipment
    SENT = "SENT"  # 201
    ALREADY_EXISTED = "ALREADY_EXISTED"  # 409
    REJECTED = "REJECTED"  # 422, or the note could not be mapped
    FAILED = "FAILED"  # 5xx or no connection after the retries
    # What Expreso answered when asked for the status of a shipment
    STATUS_CHECKED = "STATUS_CHECKED"  # 200
    STATUS_CHECK_FAILED = "STATUS_CHECK_FAILED"  # 404, 5xx, no connection
    # Closes an operation
    BATCH_FINISHED = "BATCH_FINISHED"


# --- detail formats ----------------------------------------------------------

class IgnoredDetail(BaseModel):
    carrier: str  # as it came in the export


class InvalidDetail(BaseModel):
    errors: list[FieldError]
    raw: dict[str, Any]  # the note as it came in the export


class DuplicateDetail(BaseModel):
    first_position: int  # position of the first occurrence in the submission, from 0


class ApiCallDetail(BaseModel):
    """A call to Expreso (or the reason it was not made). Shared by every API event."""

    http_status: int | None = None  # None if there was no response
    attempts: int = 0  # 0 if the call was not made
    request: dict[str, Any] | None = None  # what we sent
    response: dict[str, Any] | None = None  # what Expreso answered, as it came
    error: str | None = None  # our reading of what went wrong, if anything


class BatchFinishedDetail(BaseModel):
    operation: Literal["submit", "refresh"]
    counts: dict[str, int]


DETAIL_MODELS: dict[EventType, type[BaseModel]] = {
    EventType.IGNORED: IgnoredDetail,
    EventType.INVALID: InvalidDetail,
    EventType.DUPLICATE: DuplicateDetail,
    EventType.SENT: ApiCallDetail,
    EventType.ALREADY_EXISTED: ApiCallDetail,
    EventType.REJECTED: ApiCallDetail,
    EventType.FAILED: ApiCallDetail,
    EventType.STATUS_CHECKED: ApiCallDetail,
    EventType.STATUS_CHECK_FAILED: ApiCallDetail,
    EventType.BATCH_FINISHED: BatchFinishedDetail,
}

# Events that are about a shipment Expreso knows, so they must carry its tracking_id.
NEEDS_TRACKING_ID = {
    EventType.SENT,
    EventType.ALREADY_EXISTED,
    EventType.STATUS_CHECKED,
    EventType.STATUS_CHECK_FAILED,
}


# --- events ------------------------------------------------------------------

class NewEvent(BaseModel):
    """An event about to be recorded. Checks that it has the shape its type requires."""

    type: EventType
    detail: BaseModel
    note_number: str | None = None
    tracking_id: str | None = None
    shipment_status: ExpresoShipmentStatus | None = None

    @model_validator(mode="after")
    def _check_shape(self) -> "NewEvent":
        expected = DETAIL_MODELS.get(self.type)
        if expected is None or not isinstance(self.detail, expected):
            raise ValueError(f"{self.type} needs a detail of type {expected and expected.__name__}")
        if self.type in NEEDS_TRACKING_ID and not self.tracking_id:
            raise ValueError(f"{self.type} needs a tracking_id")
        if self.type == EventType.BATCH_FINISHED and (self.note_number or self.tracking_id):
            raise ValueError("BATCH_FINISHED belongs to no note and no shipment")
        if self.type == EventType.STATUS_CHECKED and self.shipment_status is None:
            raise ValueError("STATUS_CHECKED needs a shipment_status")
        if self.type != EventType.STATUS_CHECKED and self.shipment_status is not None:
            raise ValueError("only STATUS_CHECKED carries a shipment_status")
        return self


class Event(BaseModel):
    """An event as it was recorded."""

    id: int
    batch_id: str
    occurred_at: datetime  # UTC
    type: EventType
    note_number: str | None
    tracking_id: str | None
    shipment_status: ExpresoShipmentStatus | None
    detail: dict[str, Any]

from datetime import date, datetime

from pydantic import BaseModel

from app.domain.dto import ExpresoShipmentStatus
from app.domain.event import Event, EventType


class ShipmentState(BaseModel):
    """Where a shipment is, according to its latest STATUS_CHECKED event."""

    note_number: str | None
    tracking_id: str
    status: ExpresoShipmentStatus
    estimated_delivery: date | None
    checked_at: datetime

    @classmethod
    def from_event(cls, event: Event) -> "ShipmentState":
        response = event.detail.get("response") or {}
        return cls(
            note_number=event.note_number,
            tracking_id=event.tracking_id,
            status=event.shipment_status,
            estimated_delivery=response.get("estimated_delivery"),
            checked_at=event.occurred_at,
        )


class BatchSummary(BaseModel):
    batch_id: str
    started_at: datetime
    finished: bool
    operation: str | None  # "submit" or "refresh"; empty while the batch is open
    counts: dict[str, int]


class RefreshResult(BaseModel):
    batch_id: str
    checked: int = 0  # shipments whose status Expreso answered
    failed: int = 0  # shipments whose status could not be read


class SubmitResult(BaseModel):
    """What happened to the notes of one submission. Computed from its events."""

    batch_id: str
    received: int = 0
    ignored: int = 0  # not Expreso Andino
    invalid: int = 0  # Expreso Andino but breaks a business rule
    duplicates: int = 0  # repeated inside the submission
    sent: int = 0  # Expreso created the shipment (201)
    already_existed: int = 0  # Expreso already had it (409)
    rejected: int = 0  # Expreso refused the data, or the note could not be mapped
    failed: int = 0  # Expreso kept failing; submit the export again to retry

    @classmethod
    def from_counts(cls, batch_id: str, received: int, counts: dict[str, int]) -> "SubmitResult":
        return cls(
            batch_id=batch_id,
            received=received,
            ignored=counts.get(EventType.IGNORED, 0),
            invalid=counts.get(EventType.INVALID, 0),
            duplicates=counts.get(EventType.DUPLICATE, 0),
            sent=counts.get(EventType.SENT, 0),
            already_existed=counts.get(EventType.ALREADY_EXISTED, 0),
            rejected=counts.get(EventType.REJECTED, 0),
            failed=counts.get(EventType.FAILED, 0),
        )


class BatchReport(BaseModel):
    """The log of a batch, as returned by GET /batches/{batch_id}."""

    batch_id: str
    finished: bool  # has its BATCH_FINISHED event
    counts: dict[str, int]  # events by type, computed
    events: list[Event]

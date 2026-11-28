"""The bodies the read endpoints answer with."""
from datetime import date, datetime

from pydantic import BaseModel

from app.domain.event import Event
from app.domain.shipment_status import ExpresoShipmentStatus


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


class BatchReport(BaseModel):
    """The log of a batch, as returned by GET /batches/{batch_id}."""

    batch_id: str
    finished: bool  # has its BATCH_FINISHED event
    counts: dict[str, int]  # events by type, computed
    events: list[Event]

"""The bodies the read endpoints answer with."""
from datetime import date, datetime

from pydantic import BaseModel

from app.domain.shipment_status import ExpresoShipmentStatus


class ShipmentState(BaseModel):
    """A shipment Expreso knows and where it is, as of the last time it was asked."""

    note_number: str
    tracking_id: str
    status: ExpresoShipmentStatus | None  # empty until Expreso answers a status check
    estimated_delivery: date | None
    checked_at: datetime | None

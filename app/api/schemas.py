"""The bodies the read endpoints answer with."""
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.domain.outcomes import FieldError
from app.domain.shipment_status import ExpresoShipmentStatus


class Page[T](BaseModel):
    """A page of a list: `total` is how many there are in all, with the same filters."""

    items: list[T]
    total: int


class ShipmentOut(BaseModel):
    """A shipment Expreso knows: what we sent, and where it is as of the last time we asked."""

    note_number: str
    tracking_id: str
    recipient_name: str
    city: str
    province: str
    zip_code: str
    service: str  # as Expreso names it: `standard` or `express`
    packages: int
    weight_kg: float
    declared_value: float
    status: ExpresoShipmentStatus | None  # empty until Expreso answers a status check
    estimated_delivery: date | None
    checked_at: datetime | None
    created_at: datetime
    late: bool  # should have arrived (still `CREATED` or `IN_TRANSIT`) and the date has passed


class ShipmentSummary(BaseModel):
    """The numbers of the shipments dashboard, and the values its filters can take."""

    total: int
    by_status: dict[str, int]  # every status, and `unchecked` for the ones never read
    late: int
    attention: int  # in `EXCEPTION` or late
    provinces: list[str]
    services: list[str]


class UnsentNote(BaseModel):
    """A note that did not become a shipment: the last time we tried to create it."""

    note_number: str
    recipient_name: str | None
    batch_id: str
    last_attempt_at: datetime
    http_status: int | None  # empty if Expreso did not answer
    attempts: int
    reason: str | None  # what Expreso said, or why it could not be reached
    errors: list[FieldError]  # the fields Expreso refused, if it did (a 422)


class LogEntryOut(BaseModel):
    """One call to Expreso."""

    id: int
    batch_id: str
    operation: Literal["submit", "refresh"]
    created_at: datetime
    note_number: str | None
    action: Literal["provinces", "create", "status"]
    http_status: int | None
    attempts: int
    tracking_id: str | None
    request: dict[str, Any] | None
    response: dict[str, Any] | None
    error: str | None


class OperationOut(BaseModel):
    """A submission or a refresh: the calls that share a `batch_id`."""

    batch_id: str
    operation: Literal["submit", "refresh"]
    started_at: datetime
    ended_at: datetime
    calls: int
    notes: int
    by_http_status: dict[str, int]  # `no_response` when there was none

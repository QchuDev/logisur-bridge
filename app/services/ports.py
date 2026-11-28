"""What the services need from the outside world, as an interface.

The services depend on this, not on the HTTP client, so they can be tested
with a fake and the carrier could be replaced.
"""
from dataclasses import dataclass
from typing import Protocol

from app.domain.delivery_note import DeliveryNote


class UnknownProvince(ValueError):
    """The province of a note matches none of the carrier's."""


@dataclass(frozen=True)
class CallResult:
    """What a call to the carrier produced. Nothing raises for an HTTP error.

    `error` is None when the carrier answered what the call expects, with the
    shape it needs:
    - `get_provinces`: 200 with `provinces`.
    - `create_shipment`: 201 or 409 with `tracking_id`, or 422 with `error`.
    - `get_shipment_status`: 200 with a valid `status`.
    Anything else sets `error` to our reading of what went wrong: the `error` of the
    carrier's body, `connection_error`, `http_<status>` (not JSON) or `unexpected_response`.
    """

    http_status: int | None  # None if there was no response
    attempts: int  # how many requests were made, retries included
    body: dict | None  # the JSON object as the carrier sent it, None if there was none
    error: str | None = None


class ShipmentGateway(Protocol):
    """The carrier."""

    def get_provinces(self) -> CallResult: ...

    def build_payload(self, note: DeliveryNote, provinces: list[str]) -> dict:
        """The body of `create_shipment` for a note, in the carrier's format.

        `provinces` are the ones `get_provinces` returned. Raises `UnknownProvince` if the
        province of the note matches none.
        """
        ...

    def create_shipment(self, payload: dict) -> CallResult: ...

    def get_shipment_status(self, tracking_id: str) -> CallResult: ...

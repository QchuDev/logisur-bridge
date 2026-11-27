"""What the services need from the outside world, as interfaces.

The services depend on these, not on the HTTP client, so they can be tested
with a fake and the carrier could be replaced.
"""
from typing import Protocol, runtime_checkable

from app.domain.dto import (
    ApiResult,
    DuplicateShipmentResponse,
    ErrorResponse,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ShipmentStatusResponse,
    ValidationErrorResponse,
)

CreateShipmentBody = (
    ShipmentCreatedResponse | DuplicateShipmentResponse | ValidationErrorResponse | ErrorResponse
)


@runtime_checkable
class ShipmentGateway(Protocol):
    """The carrier. No method raises for an HTTP error: the outcome is in the result."""

    def get_provinces(self) -> ApiResult[ProvincesResponse | ErrorResponse]: ...

    def create_shipment(self, payload: dict) -> ApiResult[CreateShipmentBody]: ...

    def get_shipment_status(
        self, tracking_id: str
    ) -> ApiResult[ShipmentStatusResponse | ErrorResponse]: ...

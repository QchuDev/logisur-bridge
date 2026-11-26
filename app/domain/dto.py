"""DTOs for the responses of the Expreso Andino API (see docs/consigna/caso-expreso-kit/API.md)."""
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field


class ExpresoShipmentStatus(StrEnum):
    CREATED = "CREATED"
    IN_TRANSIT = "IN_TRANSIT"
    DELIVERED = "DELIVERED"
    EXCEPTION = "EXCEPTION"


class ShipmentCreatedResponse(BaseModel):
    """201 on POST /v1/shipments."""

    tracking_id: str
    external_ref: str


class DuplicateShipmentResponse(BaseModel):
    """409 on POST /v1/shipments: the external_ref already exists."""

    error: str
    message: str | None = None
    tracking_id: str


class FieldError(BaseModel):
    field: str
    message: str


class ValidationErrorResponse(BaseModel):
    """422 on POST /v1/shipments."""

    error: str
    details: list[FieldError] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    """Generic error body: 400, 401, 404, 500 and 503."""

    error: str
    message: str | None = None


class ProvincesResponse(BaseModel):
    """200 on GET /v1/provinces."""

    provinces: list[str]


class ShipmentSummary(BaseModel):
    tracking_id: str
    external_ref: str


class ShipmentSearchResponse(BaseModel):
    """200 on GET /v1/shipments?external_ref=..."""

    items: list[ShipmentSummary] = Field(default_factory=list)


class ShipmentStatusResponse(BaseModel):
    """200 on GET /v1/shipments/{tracking_id}."""

    tracking_id: str
    external_ref: str
    status: ExpresoShipmentStatus
    estimated_delivery: date

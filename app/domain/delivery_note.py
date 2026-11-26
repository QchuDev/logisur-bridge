"""Delivery note (remito) schemas.

- `DeliveryNoteInput`: what arrives from the LogiSur export. It only requires
  the structure, so notes with bad data can still be stored.
- `DeliveryNote`: the clean, validated note, following the Expreso Andino API rules.

The input models read the Spanish keys of the export through field aliases.
"""
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def _normalize_number(value):
    """Accepts 145.1, "145.1" and "145,1"."""
    if isinstance(value, str):
        return value.strip().replace(",", ".")
    return value


Number = Annotated[Decimal, BeforeValidator(_normalize_number)]


class DeliveryService(StrEnum):
    NORMAL = "NORMAL"
    URGENT = "URGENTE"


class DispatchStatus(StrEnum):
    """State of a stored note with respect to the Expreso Andino API."""

    PENDING = "PENDING"  # stored, not sent yet (or sending failed and can be retried)
    SENT = "SENT"  # Expreso created the shipment; we have its tracking_id
    REJECTED = "REJECTED"  # Expreso refused the data (422); retrying will not help


# --- Input: export structure, no business rules -----------------------------

class RecipientInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(alias="razon_social")
    street: str = Field(alias="direccion")
    city: str = Field(alias="localidad")
    province: str = Field(alias="provincia")
    zip_code: str = Field(alias="codigo_postal")
    phone: str | None = Field(default=None, alias="telefono")


class DeliveryNoteInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    note_number: str = Field(alias="nro_remito")
    note_date: str = Field(alias="fecha_remito")
    customer: str = Field(alias="cliente")
    recipient: RecipientInput = Field(alias="destinatario")
    packages: int = Field(alias="bultos")
    weight_kg: float | str = Field(alias="peso_kg")
    volume_m3: float = Field(alias="volumen_m3")
    declared_value: float = Field(alias="valor_declarado")
    carrier: str = Field(alias="transportista")
    service: str = Field(alias="servicio")
    notes: str = Field(default="", alias="observaciones")

    def to_delivery_note(self) -> "DeliveryNote":
        """Applies the business rules. Raises `ValidationError` if they are not met."""
        return DeliveryNote.model_validate(self.model_dump())


# --- Domain: validated delivery note ----------------------------------------

class Recipient(BaseModel):
    name: NonEmptyStr
    street: NonEmptyStr
    city: NonEmptyStr
    province: NonEmptyStr
    zip_code: NonEmptyStr
    phone: str | None = None


class DeliveryNote(BaseModel):
    note_number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^R-\d{8}$")]
    note_date: date
    customer: NonEmptyStr
    recipient: Recipient
    packages: Annotated[int, Field(ge=1)]
    weight_kg: Annotated[Number, Field(gt=0)]
    volume_m3: Annotated[Number, Field(ge=0)]
    declared_value: Annotated[Number, Field(ge=0)]
    carrier: NonEmptyStr
    service: DeliveryService
    notes: str = ""

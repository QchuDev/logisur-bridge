"""The delivery note (remito) of the LogiSur export, following the Expreso Andino API rules.

The model reads the Spanish keys of the export through field aliases, and also
accepts the English field names. Validating a note that breaks a rule raises
`ValidationError`; `field_path` turns the location of each error into the
English path the API reports (`recipient.zip_code`).
"""
from collections.abc import Iterable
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


class Recipient(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: NonEmptyStr = Field(alias="razon_social")
    street: NonEmptyStr = Field(alias="direccion")
    city: NonEmptyStr = Field(alias="localidad")
    province: NonEmptyStr = Field(alias="provincia")
    zip_code: NonEmptyStr = Field(alias="codigo_postal")
    phone: str | None = Field(default=None, alias="telefono")


class DeliveryNote(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    note_number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^R-\d{8}$")] = (
        Field(alias="nro_remito")
    )
    note_date: date = Field(alias="fecha_remito")
    customer: NonEmptyStr = Field(alias="cliente")
    recipient: Recipient = Field(alias="destinatario")
    packages: int = Field(alias="bultos", ge=1)
    weight_kg: Number = Field(alias="peso_kg", gt=0)
    volume_m3: Number = Field(alias="volumen_m3", ge=0)
    declared_value: Number = Field(alias="valor_declarado", ge=0)
    carrier: NonEmptyStr = Field(alias="transportista")
    service: DeliveryService = Field(alias="servicio")
    notes: str = Field(default="", alias="observaciones")


_NAME_OF_ALIAS = {
    field.alias: name
    for model in (DeliveryNote, Recipient)
    for name, field in model.model_fields.items()
    if field.alias
}


def field_path(location: Iterable) -> str:
    """('destinatario', 'codigo_postal') -> 'recipient.zip_code'."""
    return ".".join(_NAME_OF_ALIAS.get(str(part), str(part)) for part in location)

"""Turns a validated DeliveryNote into the payload of POST /v1/shipments."""
import unicodedata

from app.domain.delivery_note import DeliveryNote, DeliveryService

# Spellings found in the export that are not the province name without accents.
# The values must be names of the province list of the Expreso API.
# "BA" is read as Buenos Aires province; the city is always "CABA" or "Capital Federal".
PROVINCE_ALIASES = {
    "caba": "Ciudad Autónoma de Buenos Aires",
    "capital federal": "Ciudad Autónoma de Buenos Aires",
    "ba": "Buenos Aires",
    "bs. as.": "Buenos Aires",
    "bs as": "Buenos Aires",
    "cba": "Córdoba",
}

SERVICES = {
    DeliveryService.NORMAL: "standard",
    DeliveryService.URGENT: "express",
}


def _key(text: str) -> str:
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return " ".join(text.lower().split())


def normalize_province(raw: str, provinces: list[str]) -> str:
    """Returns the exact name from `provinces` (GET /v1/provinces).

    Raises ValueError if `raw` matches no province, directly or through an alias.
    """
    by_key = {_key(p): p for p in provinces}
    key = _key(raw)
    if key in PROVINCE_ALIASES:
        key = _key(PROVINCE_ALIASES[key])
    if key in by_key:
        return by_key[key]
    raise ValueError(f"unknown province: {raw!r}")


def to_shipment_payload(note: DeliveryNote, provinces: list[str]) -> dict:
    recipient = note.recipient
    return {
        "external_ref": note.note_number,
        "recipient": {
            "name": recipient.name,
            "street": recipient.street,
            "city": recipient.city,
            "province": normalize_province(recipient.province, provinces),
            "zip_code": recipient.zip_code,
            "phone": recipient.phone,
        },
        "packages": note.packages,
        "weight_kg": float(note.weight_kg),
        "declared_value": float(note.declared_value),
        "service": SERVICES[note.service],
    }

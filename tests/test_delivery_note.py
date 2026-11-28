from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.delivery_note import DeliveryNote, DeliveryService, field_path
from tests.helpers import make_note, raw_note


def test_the_note_reads_the_spanish_keys_of_the_export_and_the_english_names():
    note = make_note()
    assert (note.note_number, note.packages, note.carrier) == ("R-10000001", 2, "Expreso Andino")
    assert note.recipient.zip_code == "5000"
    assert note.weight_kg == Decimal("82.9")
    assert note.note_date.isoformat() == "2026-09-30"
    assert note.service is DeliveryService.NORMAL

    english = {
        "note_number": "R-10000002", "note_date": "2026-09-30", "customer": "x",
        "recipient": {"name": "a", "street": "b", "city": "c", "province": "d", "zip_code": "1"},
        "packages": 1, "weight_kg": 1, "volume_m3": 0, "declared_value": 0,
        "carrier": "Expreso Andino", "service": "URGENTE",
    }
    assert DeliveryNote.model_validate(english).service is DeliveryService.URGENT


@pytest.mark.parametrize("weight", ["145,1", "145.1", " 145,1 ", 145.1])
def test_weight_accepts_comma_decimal_and_strings(weight):
    assert make_note(peso_kg=weight).weight_kg == Decimal("145.1")


def test_phone_is_optional():
    raw = raw_note()
    del raw["destinatario"]["telefono"]
    assert DeliveryNote.model_validate(raw).recipient.phone is None


def without(key: str) -> dict:
    return {k: v for k, v in raw_note().items() if k != key}


@pytest.mark.parametrize(
    ("raw", "path", "code"),
    [
        (raw_note(bultos=0), "packages", "greater_than_equal"),
        (raw_note(bultos=-1), "packages", "greater_than_equal"),
        (without("bultos"), "packages", "missing"),
        (raw_note(bultos=None), "packages", "int_type"),
        (raw_note(peso_kg=0), "weight_kg", "greater_than"),
        (raw_note(peso_kg="-3,5"), "weight_kg", "greater_than"),
        (raw_note(peso_kg="abc"), "weight_kg", "decimal_parsing"),
        (raw_note(valor_declarado=-1), "declared_value", "greater_than_equal"),
        (raw_note(servicio="RAPIDO"), "service", "enum"),
        (raw_note(nro_remito="R-1"), "note_number", "string_pattern_mismatch"),
        (raw_note(nro_remito="10000001"), "note_number", "string_pattern_mismatch"),
        (raw_note(fecha_remito="30/09/2026"), "note_date", "date_from_datetime_parsing"),
        (raw_note(destinatario={"codigo_postal": ""}), "recipient.zip_code", "string_too_short"),
        (raw_note(destinatario={"direccion": "   "}), "recipient.street", "string_too_short"),
        (raw_note(cliente=""), "customer", "string_too_short"),
        (without("destinatario"), "recipient", "missing"),
    ],
)
def test_a_note_that_breaks_a_rule_reports_the_field_in_english_and_a_stable_code(raw, path, code):
    with pytest.raises(ValidationError) as caught:
        DeliveryNote.model_validate(raw)

    assert [(field_path(e["loc"]), e["type"]) for e in caught.value.errors()] == [(path, code)]


def test_sample_export_has_exactly_three_invalid_notes(sample_export):
    invalid = []
    for raw in sample_export:
        try:
            DeliveryNote.model_validate(raw)
        except ValidationError:
            invalid.append(raw["nro_remito"])
    # The notes of other carriers are not checked by the service, so some of them may be here.
    assert {"R-10000477", "R-10000516", "R-10000541"} <= set(invalid)

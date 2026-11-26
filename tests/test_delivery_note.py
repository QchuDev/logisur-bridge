from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.delivery_note import DeliveryNoteInput, DeliveryService
from tests.helpers import make_input, make_note, raw_note


def test_input_reads_the_spanish_keys_of_the_export():
    note = make_input()
    assert note.note_number == "R-10000001"
    assert note.recipient.zip_code == "5000"
    assert note.packages == 2
    assert note.carrier == "Expreso Andino"


def test_input_requires_the_structure():
    raw = raw_note()
    del raw["destinatario"]
    with pytest.raises(ValidationError):
        DeliveryNoteInput.model_validate(raw)


def test_input_accepts_bad_business_values_so_they_can_be_counted():
    note = make_input(bultos=0, destinatario={"codigo_postal": ""})
    assert note.packages == 0


def test_valid_note_is_converted_to_domain_types():
    note = make_note()
    assert note.weight_kg == Decimal("82.9")
    assert note.note_date.isoformat() == "2026-09-30"
    assert note.service is DeliveryService.NORMAL


@pytest.mark.parametrize("weight", ["145,1", "145.1", " 145,1 ", 145.1])
def test_weight_accepts_comma_decimal_and_strings(weight):
    assert make_note(peso_kg=weight).weight_kg == Decimal("145.1")


def test_urgent_service():
    assert make_note(servicio="URGENTE").service is DeliveryService.URGENT


@pytest.mark.parametrize(
    "changes",
    [
        {"bultos": 0},
        {"bultos": -1},
        {"peso_kg": 0},
        {"peso_kg": "-3,5"},
        {"peso_kg": "abc"},
        {"valor_declarado": -1},
        {"servicio": "RAPIDO"},
        {"nro_remito": "R-1"},
        {"nro_remito": "10000001"},
        {"fecha_remito": "30/09/2026"},
        {"destinatario": {"codigo_postal": ""}},
        {"destinatario": {"direccion": "   "}},
        {"cliente": ""},
    ],
)
def test_business_rules_reject_invalid_notes(changes):
    with pytest.raises(ValidationError):
        make_note(**changes)


def test_phone_is_optional():
    raw = raw_note()
    del raw["destinatario"]["telefono"]
    note = DeliveryNoteInput.model_validate(raw).to_delivery_note()
    assert note.recipient.phone is None


def test_sample_export_has_exactly_three_invalid_notes(sample_export):
    invalid = []
    for raw in sample_export:
        try:
            DeliveryNoteInput.model_validate(raw).to_delivery_note()
        except ValidationError:
            invalid.append(raw["nro_remito"])
    assert sorted(invalid) == ["R-10000477", "R-10000516", "R-10000541"]

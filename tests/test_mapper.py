import pytest

from app.adapters.expreso.mapper import normalize_province, to_shipment_payload
from tests.helpers import PROVINCES, make_note


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Córdoba", "Córdoba"),
        ("Tucuman", "Tucumán"),
        ("NEUQUEN", "Neuquén"),
        ("  santa   fe ", "Santa Fe"),
        ("CABA", "Ciudad Autónoma de Buenos Aires"),
        ("Capital Federal", "Ciudad Autónoma de Buenos Aires"),
        ("BA", "Buenos Aires"),
        ("Bs. As.", "Buenos Aires"),
        ("Cba", "Córdoba"),
    ],
)
def test_normalize_province(raw, expected):
    assert normalize_province(raw, PROVINCES) == expected


def test_unknown_province_raises():
    with pytest.raises(ValueError, match="Atlantis"):
        normalize_province("Atlantis", PROVINCES)


def test_alias_must_point_to_a_province_of_the_api():
    with pytest.raises(ValueError):
        normalize_province("Cba", ["Salta"])


def test_payload_matches_the_api_format():
    payload = to_shipment_payload(
        make_note(servicio="URGENTE", peso_kg="145,1", destinatario={"provincia": "Cba"}),
        PROVINCES,
    )
    assert payload == {
        "external_ref": "R-10000001",
        "recipient": {
            "name": "Ferretería El Tornillo",
            "street": "Sarmiento 3442",
            "city": "Córdoba",
            "province": "Córdoba",
            "zip_code": "5000",
            "phone": "1146366340",
        },
        "packages": 2,
        "weight_kg": 145.1,
        "declared_value": 1500.5,
        "service": "express",
    }


def test_normal_service_is_standard():
    assert to_shipment_payload(make_note(), PROVINCES)["service"] == "standard"


def test_payload_with_unknown_province_raises():
    note = make_note(destinatario={"provincia": "Atlantis"})
    with pytest.raises(ValueError):
        to_shipment_payload(note, PROVINCES)

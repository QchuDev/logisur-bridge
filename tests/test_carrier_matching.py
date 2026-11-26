import pytest

from app.carrier_matching import is_same_carrier


@pytest.mark.parametrize(
    "raw",
    [
        "Expreso Andino",
        "EXPRESO ANDINO",
        "expreso andino",
        "EXPRESO ANDINO ",  # trailing space, as in the export
        "  Expreso   Andino  ",
        "Exp. Andino",  # abbreviation, as in the export
        "Exp.Andino",
        "Ex. Andino",
        "Exp. And.",
        "Expréso Andino",  # accent
    ],
)
def test_matches_expreso_andino(raw):
    assert is_same_carrier(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "Cruz del Norte",
        "CRUZ DEL NORTE",
        "TRANSPORTE LITORAL",
        "RETIRA CLIENTE",
        "Expreso",  # missing word
        "Exp. Andina",  # abbreviation of a different word
        "Expreso Andino SA",  # extra word
        "Exp Andino",  # no dot: not an abbreviation marker
        "",
        None,
        123,
    ],
)
def test_does_not_match_other_carriers(raw):
    assert not is_same_carrier(raw)


def test_matches_custom_canonical_name():
    assert is_same_carrier("Cruz d. Norte", canonical="cruz del norte")


def test_sample_export_has_24_expreso_andino_notes(sample_export):
    matches = [n for n in sample_export if is_same_carrier(n["transportista"])]
    assert len(matches) == 24

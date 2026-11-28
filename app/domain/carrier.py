"""Normalization of the `transportista` (carrier) field of the LogiSur export."""
import re
import unicodedata

from app.config.rules import CARRIER_NAME


def _tokens(text):
    """Lowercase, accent-free words; a '.' stays attached to its word and ends it."""
    text = unicodedata.normalize("NFD", text)  # Splits é -> e + accent mark
    text = "".join(c for c in text if unicodedata.category(c) != "Mn").lower()  # Drops the accent marks
    text = text.replace(".", ". ")  # Exp.Andino -> Exp. Andino
    return re.sub(r"\s+", " ", text).strip().split(" ")  # One token per word


def _token_matches(raw, full):
    if raw == full:
        return True
    # Abbreviation: "exp." matches "expreso" (prefix of at least 1 letter)
    return len(raw) > 1 and raw.endswith(".") and full.startswith(raw[:-1])


def is_same_carrier(raw, canonical=CARRIER_NAME):
    """True if `raw` is the canonical carrier, spelled out or with abbreviated words."""
    if not isinstance(raw, str):
        return False
    a, b = _tokens(raw), _tokens(canonical)
    return len(a) == len(b) and all(_token_matches(x, y) for x, y in zip(a, b))

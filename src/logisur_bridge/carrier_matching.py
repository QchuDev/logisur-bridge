"""Normalización del campo `transportista` del export de LogiSur."""
import re
import unicodedata

CANONICAL_CARRIER = "expreso andino"


def _tokens(text):
    """Minúsculas, sin tildes; el '.' queda pegado a su palabra y corta la palabra."""
    text = unicodedata.normalize("NFD", text)   # Separa a é -> e'
    text = "".join(c for c in text if unicodedata.category(c) != "Mn").lower() # Elimina el '
    text = text.replace(".", ". ")  # Pre.Suf -> Pre. Suf 
    return re.sub(r"\s+", " ", text).strip().split(" ") # Lista con los tokens por separado,


def _token_matches(raw, full):
    if raw == full:
        return True
    # Abreviatura: "exp." coincide con "expreso" (prefijo de al menos 1 letra)
    return len(raw) > 1 and raw.endswith(".") and full.startswith(raw[:-1])


def is_same_carrier(raw, canonical=CANONICAL_CARRIER):
    """True si `raw` es el transportista canónico, exacto o con palabras abreviadas."""
    if not isinstance(raw, str):
        return False
    a, b = _tokens(raw), _tokens(canonical)
    return len(a) == len(b) and all(_token_matches(x, y) for x, y in zip(a, b))

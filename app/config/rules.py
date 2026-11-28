"""Business data that is the same in every deployment.

The modules with logic import these values and do not repeat them. What changes
with the deployment (URLs, keys, paths, timeouts) is in `settings.py`.
"""

# --- carrier --------------------------------------------------------------------------

# The export has notes of every carrier; only this one is sent to Expreso.
CARRIER_NAME = "expreso andino"

# --- Expreso Andino API -----------------------------------------------------------------

# HTTP statuses worth trying again: the failure is on their side.
RETRYABLE_STATUS = {500, 503}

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

# Service of the LogiSur export (`DeliveryService` value) -> service of Expreso.
SERVICE_MAP = {
    "NORMAL": "standard",
    "URGENTE": "express",
}

# --- pagination of the read endpoints ----------------------------------------------------

BATCHES_DEFAULT_LIMIT = 50
BATCHES_MAX_LIMIT = 200
EVENTS_DEFAULT_LIMIT = 100
EVENTS_MAX_LIMIT = 500

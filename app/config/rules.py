"""Business data that is the same in every deployment.

The modules with logic import these values and do not repeat them. What changes
with the deployment (URLs, keys, paths, timeouts) is in `settings.py`.
"""

from datetime import timedelta, timezone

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

# --- shipments --------------------------------------------------------------------------

# A shipment in one of these statuses is late when its estimated delivery date has passed.
OPEN_STATUSES = ("CREATED", "IN_TRANSIT")

# The day of the business is the Argentine one. Argentina has no daylight saving time, so a
# fixed offset is exact (and needs no timezone database in the container).
BUSINESS_TZ = timezone(timedelta(hours=-3))

# --- pagination of the read endpoints ----------------------------------------------------

SHIPMENTS_DEFAULT_LIMIT = 50  # also for the unsent notes and the operations
SHIPMENTS_MAX_LIMIT = 200
LOG_DEFAULT_LIMIT = 100
LOG_MAX_LIMIT = 500

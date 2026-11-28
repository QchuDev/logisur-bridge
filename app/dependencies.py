"""Builds the objects the controllers need. Tests replace these with `dependency_overrides`."""
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request

from app.adapters.sqlite_store import Store
from app.config.rules import BUSINESS_TZ
from app.config.settings import get_settings
from app.services.shipment_service import ShipmentService


@lru_cache
def get_store() -> Store:
    return Store(get_settings().db_path)


def get_shipment_service(
    request: Request,
    store: Annotated[Store, Depends(get_store)],
) -> ShipmentService:
    """The Expreso client is the one the app created on startup (see `create_app`)."""
    return ShipmentService(request.app.state.expreso_client, store)


def business_today(now: datetime | None = None) -> date:
    """The current day in Argentina, which is not the day of the server (UTC) at night."""
    return (now or datetime.now(UTC)).astimezone(BUSINESS_TZ).date()


def get_today() -> date:
    """What day it is, to say which shipments are late. Tests replace it."""
    return business_today()

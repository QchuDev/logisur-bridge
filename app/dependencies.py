"""Builds the objects the controllers need. Tests replace these with `dependency_overrides`."""
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request

from app.adapters.sqlite_store import Store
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

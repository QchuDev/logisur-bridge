"""Builds the objects the controllers need. Tests replace these with `dependency_overrides`."""
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request

from app.adapters.sqlite_store import EventRepository
from app.config.settings import get_settings
from app.services.shipment_service import ShipmentService


@lru_cache
def get_event_repository() -> EventRepository:
    return EventRepository(get_settings().db_path)


def get_shipment_service(
    request: Request,
    events: Annotated[EventRepository, Depends(get_event_repository)],
) -> ShipmentService:
    """The Expreso client is the one the app created on startup (see `create_app`)."""
    return ShipmentService(request.app.state.expreso_client, events)

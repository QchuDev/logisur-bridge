"""Builds the objects the controllers need. Tests replace these with `dependency_overrides`."""
from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from app.clients.expreso_client import ExpresoClient
from app.repositories.event_repository import EventRepository
from app.services.shipment_service import ShipmentService


@lru_cache
def get_event_repository() -> EventRepository:
    return EventRepository()


def get_shipment_service(
    events: Annotated[EventRepository, Depends(get_event_repository)],
) -> ShipmentService:
    return ShipmentService(ExpresoClient(), events)

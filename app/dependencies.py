"""Builds the objects the controllers need. Tests replace these with `dependency_overrides`."""
from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from app.clients.expreso_client import ExpresoClient
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.repositories.event_repository import EventRepository
from app.services.delivery_note_service import DeliveryNoteService
from app.services.dispatch_service import DispatchService
from app.services.status_service import StatusService


@lru_cache
def get_repository() -> DeliveryNoteRepository:
    return DeliveryNoteRepository()


@lru_cache
def get_event_repository() -> EventRepository:
    return EventRepository()


def get_service(
    repository: Annotated[DeliveryNoteRepository, Depends(get_repository)],
    events: Annotated[EventRepository, Depends(get_event_repository)],
) -> DeliveryNoteService:
    return DeliveryNoteService(repository, events)


def get_dispatch_service(
    repository: Annotated[DeliveryNoteRepository, Depends(get_repository)],
    events: Annotated[EventRepository, Depends(get_event_repository)],
) -> DispatchService:
    return DispatchService(repository, ExpresoClient(), events)


def get_status_service(
    repository: Annotated[DeliveryNoteRepository, Depends(get_repository)],
) -> StatusService:
    return StatusService(repository, ExpresoClient())

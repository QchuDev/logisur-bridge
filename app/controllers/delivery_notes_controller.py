from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.clients.expreso_client import ExpresoClient
from app.domain.delivery_note import DeliveryNoteInput
from app.domain.results import DispatchResult, LoadResult
from app.exceptions import (
    BatchAlreadyFinishedError,
    BatchNotFoundError,
    ExpresoUnavailableError,
)
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.repositories.event_repository import EventRepository
from app.services.delivery_note_service import DeliveryNoteService
from app.services.dispatch_service import DispatchService

router = APIRouter(prefix="/delivery-notes", tags=["delivery-notes"])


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


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def load_delivery_notes(
    notes: list[DeliveryNoteInput],
    service: Annotated[DeliveryNoteService, Depends(get_service)],
) -> LoadResult:
    """Receives the delivery notes export exactly as it comes out of LogiSur.

    Starts a batch: the service filters by carrier, applies the business rules,
    stores the valid notes as PENDING and records an event for each note.
    Returns the `batch_id` to pass to the dispatch.
    """
    return service.load(notes)


@router.post("/dispatch")
def dispatch_delivery_notes(
    batch_id: Annotated[str, Query(description="batch_id returned by the load")],
    service: Annotated[DispatchService, Depends(get_dispatch_service)],
) -> DispatchResult:
    """Sends the PENDING notes to Expreso Andino, records an event for each and closes the batch."""
    try:
        return service.dispatch(batch_id)
    except BatchNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"unknown batch {batch_id}") from exc
    except BatchAlreadyFinishedError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"batch {batch_id} is already finished"
        ) from exc
    except ExpresoUnavailableError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

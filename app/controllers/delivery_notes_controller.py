from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.clients.expreso_client import ExpresoClient, ExpresoUnavailableError
from app.domain.delivery_note import DeliveryNoteInput
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.services.delivery_note_service import DeliveryNoteService, LoadResult
from app.services.dispatch_service import DispatchResult, DispatchService

router = APIRouter(prefix="/delivery-notes", tags=["delivery-notes"])


@lru_cache
def get_repository() -> DeliveryNoteRepository:
    return DeliveryNoteRepository()


def get_service(
    repository: Annotated[DeliveryNoteRepository, Depends(get_repository)],
) -> DeliveryNoteService:
    return DeliveryNoteService(repository)


def get_dispatch_service(
    repository: Annotated[DeliveryNoteRepository, Depends(get_repository)],
) -> DispatchService:
    return DispatchService(repository, ExpresoClient())


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def load_delivery_notes(
    notes: list[DeliveryNoteInput],
    service: Annotated[DeliveryNoteService, Depends(get_service)],
) -> LoadResult:
    """Receives the delivery notes export exactly as it comes out of LogiSur.

    Only the structure is validated here; the service filters by carrier,
    applies the business rules and stores the valid notes as PENDING.
    """
    return service.load(notes)


@router.post("/dispatch")
def dispatch_delivery_notes(
    service: Annotated[DispatchService, Depends(get_dispatch_service)],
) -> DispatchResult:
    """Sends the PENDING notes to Expreso Andino and records the outcome of each."""
    try:
        return service.dispatch()
    except ExpresoUnavailableError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

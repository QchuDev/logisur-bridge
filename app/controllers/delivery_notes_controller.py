from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.domain.delivery_note import DeliveryNoteInput
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.services.delivery_note_service import DeliveryNoteService, LoadResult

router = APIRouter(prefix="/delivery-notes", tags=["delivery-notes"])


@lru_cache
def get_service() -> DeliveryNoteService:
    return DeliveryNoteService(DeliveryNoteRepository())


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def load_delivery_notes(
    notes: list[DeliveryNoteInput],
    service: Annotated[DeliveryNoteService, Depends(get_service)],
) -> LoadResult:
    """Receives the delivery notes export exactly as it comes out of LogiSur.

    Only the structure is validated here; the service filters by carrier,
    applies the business rules and stores the valid notes.
    """
    return service.load(notes)

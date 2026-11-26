from fastapi import APIRouter, status

from app.domain.delivery_note import DeliveryNoteInput

router = APIRouter(prefix="/delivery-notes", tags=["delivery-notes"])


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def load_delivery_notes(notes: list[DeliveryNoteInput]) -> dict[str, int]:
    """Receives the delivery notes export exactly as it comes out of LogiSur.

    Only the structure is validated here. Business rules are applied later with
    `DeliveryNoteInput.to_delivery_note()`, so notes with bad data are not lost.
    """
    return {"received": len(notes)}

from typing import Annotated

from fastapi import APIRouter, Depends

from app.dependencies import get_shipment_service
from app.domain.delivery_note import DeliveryNoteInput
from app.domain.results import SubmitResult
from app.services.shipment_service import ShipmentService

router = APIRouter(prefix="/shipments", tags=["shipments"])


@router.post("")
def submit_shipments(
    notes: list[DeliveryNoteInput],
    service: Annotated[ShipmentService, Depends(get_shipment_service)],
) -> SubmitResult:
    """Creates in Expreso Andino the shipments of a list of delivery notes.

    Accepts the export exactly as it comes out of LogiSur. Only the structure is
    validated here; the service filters by carrier, applies the business rules,
    calls Expreso and records an event for everything that happens.
    Returns the counts and the `batch_id` whose log is at GET /batches/{batch_id}.
    """
    return service.submit(notes)

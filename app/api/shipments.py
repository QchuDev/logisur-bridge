from typing import Annotated

from fastapi import APIRouter, Depends

from app.adapters.sqlite_store import EventRepository
from app.api.schemas import ShipmentState
from app.dependencies import get_event_repository, get_shipment_service
from app.domain.delivery_note import DeliveryNoteInput
from app.domain.shipment_status import ExpresoShipmentStatus
from app.services.results import RefreshResult, SubmitResult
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


@router.get("")
def list_shipments(
    events: Annotated[EventRepository, Depends(get_event_repository)],
    status: ExpresoShipmentStatus | None = None,
) -> list[ShipmentState]:
    """The current status of every shipment (its latest STATUS_CHECKED), newest first."""
    states = [ShipmentState.from_event(e) for e in events.current_states()]
    return [s for s in states if status is None or s.status == status]


@router.post("/refresh")
def refresh_shipments(
    service: Annotated[ShipmentService, Depends(get_shipment_service)],
) -> RefreshResult:
    """Asks Expreso again for the status of every known shipment and records it."""
    return service.refresh()

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from app.adapters.sqlite_store import EventRepository
from app.api.schemas import ShipmentState
from app.dependencies import get_event_repository, get_shipment_service
from app.domain.shipment_status import ExpresoShipmentStatus
from app.services.results import RefreshResult, SubmitResult
from app.services.shipment_service import ShipmentService

router = APIRouter(prefix="/shipments", tags=["shipments"])


@router.post("")
def submit_shipments(
    notes: Annotated[list[Any], Body(description="The notes of the LogiSur export, as they came.")],
    service: Annotated[ShipmentService, Depends(get_shipment_service)],
) -> SubmitResult:
    """Creates in Expreso Andino the shipments of a list of delivery notes.

    Accepts the export exactly as it comes out of LogiSur. Only the list is checked
    here: each note is validated on its own, so one that is broken is reported as
    invalid (with its errors) and does not stop the others. The service filters by
    carrier, applies the business rules, calls Expreso and records an event for
    everything that happens.
    Returns the counts, what happened to each note (`results`) and the `batch_id`
    whose log is at GET /batches/{batch_id}.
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

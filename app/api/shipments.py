from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from app.adapters.sqlite_store import Store
from app.api.schemas import ShipmentState
from app.dependencies import get_shipment_service, get_store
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
    carrier, applies the business rules, and logs every call it makes to Expreso.
    Returns the counts, what happened to each note (`results`) and the `batch_id`
    that groups the log of its calls.
    """
    return service.submit(notes)


@router.get("")
def list_shipments(
    store: Annotated[Store, Depends(get_store)],
    status: ExpresoShipmentStatus | None = None,
) -> list[ShipmentState]:
    """The shipments Expreso knows, newest first, with their last known status."""
    return [ShipmentState(**row) for row in store.list_shipments(status)]


@router.post("/refresh")
def refresh_shipments(
    service: Annotated[ShipmentService, Depends(get_shipment_service)],
) -> RefreshResult:
    """Asks Expreso again for the status of every known shipment and logs it."""
    return service.refresh()

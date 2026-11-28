from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Query

from app.adapters.sqlite_store import SHIPMENT_SORT, Store
from app.api.schemas import Page, ShipmentOut, ShipmentSummary
from app.config.rules import SHIPMENTS_DEFAULT_LIMIT, SHIPMENTS_MAX_LIMIT
from app.dependencies import get_shipment_service, get_store, get_today
from app.domain.shipment_status import ExpresoShipmentStatus
from app.services.results import RefreshResult, SubmitResult
from app.services.shipment_service import ShipmentService

router = APIRouter(prefix="/shipments", tags=["shipments"])

SORT_PATTERN = f"^-?({'|'.join(SHIPMENT_SORT)})$"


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
    today: Annotated[date, Depends(get_today)],
    status: Annotated[list[ExpresoShipmentStatus] | None, Query()] = None,
    province: Annotated[list[str] | None, Query()] = None,
    service: Annotated[list[str] | None, Query(description="`standard` or `express`")] = None,
    q: Annotated[str | None, Query(description="Looks in the note, tracking id, recipient, city and zip code")] = None,
    late: Annotated[bool | None, Query(description="Only the late ones (`true`) or without them (`false`)")] = None,
    attention: Annotated[bool | None, Query(description="Only those in `EXCEPTION` or late (`true`)")] = None,
    sort: Annotated[str, Query(pattern=SORT_PATTERN, description="A field, `-` first for descending")] = "-created",
    limit: Annotated[int, Query(ge=1, le=SHIPMENTS_MAX_LIMIT)] = SHIPMENTS_DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ShipmentOut]:
    """The shipments Expreso knows, with the data we sent and their last known status.

    Several `status`, `province` or `service` mean any of them; the different filters must all
    match. Late is judged against today in Argentina.
    """
    filters = {
        "statuses": [s.value for s in status or []], "provinces": province, "services": service,
        "q": q, "late": late, "attention": attention, "today": today,
    }
    rows = store.list_shipments(**filters, sort=sort, limit=limit, offset=offset)
    return Page(items=[ShipmentOut(**row) for row in rows], total=store.count_shipments(**filters))


@router.get("/summary")
def shipments_summary(
    store: Annotated[Store, Depends(get_store)],
    today: Annotated[date, Depends(get_today)],
) -> ShipmentSummary:
    """How many shipments there are by status, how many are late or need attention, and the
    provinces and services the filters of `GET /shipments` can take."""
    summary = store.shipment_summary(today)
    by_status = {s.value: summary["by_status"].get(s.value, 0) for s in ExpresoShipmentStatus}
    by_status["unchecked"] = summary["by_status"].get(None, 0)
    return ShipmentSummary(**{**summary, "by_status": by_status})


@router.post("/refresh")
def refresh_shipments(
    service: Annotated[ShipmentService, Depends(get_shipment_service)],
) -> RefreshResult:
    """Asks Expreso again for the status of every known shipment and logs it."""
    return service.refresh()

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.adapters.sqlite_store import Store
from app.api.schemas import LogEntryOut, OperationOut, Page, UnsentNote
from app.config.rules import (
    LOG_DEFAULT_LIMIT,
    LOG_MAX_LIMIT,
    SHIPMENTS_DEFAULT_LIMIT,
    SHIPMENTS_MAX_LIMIT,
)
from app.dependencies import get_store
from app.services.results import expreso_field_errors

router = APIRouter(tags=["log"])


@router.get("/log")
def list_log(
    store: Annotated[Store, Depends(get_store)],
    note_number: str | None = None,
    tracking_id: str | None = None,
    batch_id: str | None = None,
    http_status: int | None = None,
    action: Literal["provinces", "create", "status"] | None = None,
    order: Annotated[Literal["asc", "desc"], Query(description="By time")] = "desc",
    limit: Annotated[int, Query(ge=1, le=LOG_MAX_LIMIT)] = LOG_DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[LogEntryOut]:
    """Every call made to Expreso, with what was sent and what it answered. A filter that is
    given must match."""
    filters = {
        "note_number": note_number, "tracking_id": tracking_id, "batch_id": batch_id,
        "http_status": http_status, "action": action,
    }
    rows = store.log(**filters, newest_first=order == "desc", limit=limit, offset=offset)
    return Page(items=[LogEntryOut(**row) for row in rows], total=store.count_log(**filters))


@router.get("/operations")
def list_operations(
    store: Annotated[Store, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=SHIPMENTS_MAX_LIMIT)] = SHIPMENTS_DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[OperationOut]:
    """The submissions and refreshes, newest first, each with its calls counted by HTTP status.
    The calls of one are at `GET /log?batch_id=...`."""
    rows = store.list_operations(limit=limit, offset=offset)
    return Page(items=[OperationOut(**row) for row in rows], total=store.count_operations())


@router.get("/unsent")
def list_unsent(
    store: Annotated[Store, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=SHIPMENTS_MAX_LIMIT)] = SHIPMENTS_DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[UnsentNote]:
    """The notes that did not become a shipment: the last time we tried to create each one and
    Expreso refused it or could not be reached. One that was created later is not here.
    Notes that never got to Expreso (invalid, another carrier) are only in the answer of
    `POST /shipments`."""
    notes = []
    for row in store.list_unsent(limit=limit, offset=offset):
        response = row["response"] or {}
        notes.append(
            UnsentNote(
                note_number=row["note_number"],
                recipient_name=((row["request"] or {}).get("recipient") or {}).get("name"),
                batch_id=row["batch_id"],
                last_attempt_at=row["created_at"],
                http_status=row["http_status"],
                attempts=row["attempts"],
                reason=row["error"] or response.get("error"),
                errors=expreso_field_errors(response) if row["http_status"] == 422 else [],
            )
        )
    return Page(items=notes, total=store.count_unsent())

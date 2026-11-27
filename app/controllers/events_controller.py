from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_event_repository
from app.domain.event import Event, EventType
from app.repositories.event_repository import EventRepository

router = APIRouter(prefix="/events", tags=["events"])


@router.get("")
def list_events(
    events: Annotated[EventRepository, Depends(get_event_repository)],
    type: EventType | None = None,
    batch_id: str | None = None,
    note_number: str | None = None,
    tracking_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Event]:
    """Events across batches, newest first. Every filter that is given must match."""
    return events.list_events(
        type=type, batch_id=batch_id, note_number=note_number,
        tracking_id=tracking_id, limit=limit, offset=offset,
    )

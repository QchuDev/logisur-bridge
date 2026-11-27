from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_event_repository
from app.domain.results import BatchReport
from app.repositories.event_repository import EventRepository

router = APIRouter(prefix="/batches", tags=["batches"])


@router.get("/{batch_id}")
def get_batch(
    batch_id: str,
    events: Annotated[EventRepository, Depends(get_event_repository)],
) -> BatchReport:
    """The log of a batch: whether it finished, its counts and every event, in order."""
    if not events.exists(batch_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"unknown batch {batch_id}")
    return BatchReport(
        batch_id=batch_id,
        finished=events.is_finished(batch_id),
        counts=events.counts(batch_id),
        events=events.list_by_batch(batch_id),
    )

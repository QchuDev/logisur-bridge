from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class EventType(StrEnum):
    # Load: what happened to each note of the export
    IGNORED = "IGNORED"  # not Expreso Andino
    INVALID = "INVALID"  # Expreso Andino but breaks a business rule
    DUPLICATE = "DUPLICATE"  # already stored
    STORED = "STORED"  # stored as PENDING
    # Dispatch: what happened to each note sent to Expreso
    SENT = "SENT"
    ALREADY_EXISTED = "ALREADY_EXISTED"  # Expreso answered 409
    REJECTED = "REJECTED"  # Expreso answered 422, or the note could not be mapped
    FAILED = "FAILED"  # Expreso kept failing; the note stays PENDING
    # Closes the batch
    BATCH_FINISHED = "BATCH_FINISHED"


class Event(BaseModel):
    """A fact that happened. Events are only appended, never changed."""

    id: int
    batch_id: str
    occurred_at: str
    note_number: str | None
    type: EventType
    detail: dict[str, Any]

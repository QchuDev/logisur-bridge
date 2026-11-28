"""What the use cases of `ShipmentService` return."""
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.event import EventType, FieldError


class RefreshResult(BaseModel):
    batch_id: str
    checked: int = 0  # shipments whose status Expreso answered
    failed: int = 0  # shipments whose status could not be read


class NoteResult(BaseModel):
    """What happened to one note of a submission."""

    position: int  # in the submitted list, from 0; a note may have no number
    note_number: str | None
    outcome: Literal[
        "ignored", "invalid", "duplicate", "sent", "already_existed", "rejected", "failed"
    ]
    tracking_id: str | None = None
    http_status: int | None = None  # of the call to Expreso; empty if there was no call or answer
    errors: list[FieldError] = Field(default_factory=list)  # what to fix in the note
    reason: str | None = None  # why Expreso could not be reached or failed, if that is the case


class SubmitResult(BaseModel):
    """What happened to the notes of one submission. Computed from its events."""

    batch_id: str
    received: int = 0
    ignored: int = 0  # not Expreso Andino
    invalid: int = 0  # Expreso Andino but breaks a business rule
    duplicates: int = 0  # repeated inside the submission
    sent: int = 0  # Expreso created the shipment (201)
    already_existed: int = 0  # Expreso already had it (409)
    rejected: int = 0  # Expreso refused the data, or the note could not be mapped
    failed: int = 0  # Expreso kept failing; submit the export again to retry
    results: list[NoteResult] = Field(default_factory=list)  # one per note, in order

    @classmethod
    def from_counts(
        cls, batch_id: str, counts: dict[str, int], results: list[NoteResult]
    ) -> "SubmitResult":
        return cls(
            batch_id=batch_id,
            received=len(results),
            ignored=counts.get(EventType.IGNORED, 0),
            invalid=counts.get(EventType.INVALID, 0),
            duplicates=counts.get(EventType.DUPLICATE, 0),
            sent=counts.get(EventType.SENT, 0),
            already_existed=counts.get(EventType.ALREADY_EXISTED, 0),
            rejected=counts.get(EventType.REJECTED, 0),
            failed=counts.get(EventType.FAILED, 0),
            results=results,
        )

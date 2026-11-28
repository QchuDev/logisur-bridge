"""What the use cases of `ShipmentService` return."""
from collections import Counter

from pydantic import BaseModel, Field

from app.domain.outcomes import FieldError, NoteOutcome


def expreso_field_errors(body: dict | None) -> list[FieldError]:
    """The fields Expreso says are wrong in a 422 (`details`), as errors of ours."""
    details = (body or {}).get("details")
    return [
        FieldError(field=d["field"], code="rejected_by_expreso", message=d["message"])
        for d in (details if isinstance(details, list) else [])
        if isinstance(d, dict)
        and isinstance(d.get("field"), str)
        and isinstance(d.get("message"), str)
    ]


class RefreshResult(BaseModel):
    batch_id: str
    checked: int = 0  # shipments whose status Expreso answered
    failed: int = 0  # shipments whose status could not be read


class NoteResult(BaseModel):
    """What happened to one note of a submission."""

    position: int  # in the submitted list, from 0; a note may have no number
    note_number: str | None
    outcome: NoteOutcome
    tracking_id: str | None = None
    http_status: int | None = None  # of the call to Expreso; empty if there was no call or answer
    errors: list[FieldError] = Field(default_factory=list)  # what to fix in the note
    reason: str | None = None  # why Expreso could not be reached or failed, if that is the case


class SubmitResult(BaseModel):
    """What happened to the notes of one submission."""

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
    def from_results(cls, batch_id: str, results: list[NoteResult]) -> "SubmitResult":
        count = Counter(result.outcome for result in results)
        return cls(
            batch_id=batch_id,
            received=len(results),
            ignored=count[NoteOutcome.IGNORED],
            invalid=count[NoteOutcome.INVALID],
            duplicates=count[NoteOutcome.DUPLICATE],
            sent=count[NoteOutcome.SENT],
            already_existed=count[NoteOutcome.ALREADY_EXISTED],
            rejected=count[NoteOutcome.REJECTED],
            failed=count[NoteOutcome.FAILED],
            results=results,
        )

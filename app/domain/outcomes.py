"""What can happen to a note of a submission, and how a problem with it is reported."""
from enum import StrEnum

from pydantic import BaseModel


class NoteOutcome(StrEnum):
    IGNORED = "ignored"  # not Expreso Andino
    INVALID = "invalid"  # Expreso Andino but breaks a business rule
    DUPLICATE = "duplicate"  # repeated inside the same submission
    SENT = "sent"  # Expreso created the shipment (201)
    ALREADY_EXISTED = "already_existed"  # Expreso already had it (409)
    REJECTED = "rejected"  # Expreso refused the data (422), or the note could not be mapped
    FAILED = "failed"  # Expreso kept failing, or could not be reached


class FieldError(BaseModel):
    """One thing wrong with a note: the field, a stable code and a human message.

    The code is what a program should read. For a field that breaks a rule it is the
    type of the validation error (`missing`, `greater_than_equal`, `string_too_short`...).
    """

    field: str
    code: str
    message: str

import uuid

from pydantic import ValidationError

from app.carrier_matching import is_same_carrier
from app.domain.delivery_note import DeliveryNoteInput
from app.domain.event import EventType
from app.domain.results import LoadResult
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.repositories.event_repository import EventRepository


def _errors(exc: ValidationError) -> list[dict]:
    return [
        {"field": ".".join(str(part) for part in e["loc"]), "message": e["msg"]}
        for e in exc.errors()
    ]


class DeliveryNoteService:
    def __init__(self, repository: DeliveryNoteRepository, events: EventRepository):
        self._repository = repository
        self._events = events

    def load(self, inputs: list[DeliveryNoteInput]) -> LoadResult:
        """Keeps the Expreso Andino notes that pass validation and stores them.

        Starts a new batch and records one event per note. Running it again with
        the same notes does not store anything twice.
        """
        batch_id = uuid.uuid4().hex
        result = LoadResult(batch_id=batch_id, received=len(inputs))
        for item in inputs:
            number = item.note_number
            if not is_same_carrier(item.carrier):
                result.other_carrier += 1
                self._events.add(batch_id, EventType.IGNORED, number, {"carrier": item.carrier})
                continue
            try:
                note = item.to_delivery_note()
            except ValidationError as exc:
                result.invalid += 1
                self._events.add(
                    batch_id,
                    EventType.INVALID,
                    number,
                    {"errors": _errors(exc), "raw": item.model_dump(mode="json", by_alias=True)},
                )
                continue
            if self._repository.add(note):
                result.stored += 1
                self._events.add(batch_id, EventType.STORED, number)
            else:
                result.duplicates += 1
                self._events.add(batch_id, EventType.DUPLICATE, number)
        return result

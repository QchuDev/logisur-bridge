from app.domain.dto import (
    DuplicateShipmentResponse,
    ErrorResponse,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ValidationErrorResponse,
)
from app.domain.event import EventType
from app.domain.results import DispatchResult
from app.exceptions import (
    BatchAlreadyFinishedError,
    BatchNotFoundError,
    ExpresoUnavailableError,
)
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.repositories.event_repository import EventRepository
from app.services.ports import ShipmentGateway
from app.transform import to_shipment_payload


class DispatchService:
    def __init__(
        self,
        repository: DeliveryNoteRepository,
        client: ShipmentGateway,
        events: EventRepository,
    ):
        self._repository = repository
        self._client = client
        self._events = events

    def _read_provinces(self) -> list[str]:
        body = self._client.get_provinces().body
        if not isinstance(body, ProvincesResponse):
            raise ExpresoUnavailableError(f"cannot read provinces: {body.error}")
        return body.provinces

    def dispatch(self, batch_id: str) -> DispatchResult:
        """Sends every PENDING note to Expreso, records an event for each and closes the batch.

        Also takes notes left pending by earlier batches: their events belong to this one.
        If Expreso cannot be reached at all, the batch stays open.
        """
        if not self._events.exists(batch_id):
            raise BatchNotFoundError(batch_id)
        if self._events.is_finished(batch_id):
            raise BatchAlreadyFinishedError(batch_id)

        notes = self._repository.get_pending()
        result = DispatchResult(batch_id=batch_id, pending=len(notes))
        if notes:
            provinces = self._read_provinces()
            for note in notes:
                self._send(note, provinces, batch_id, result)

        self._events.add(batch_id, EventType.BATCH_FINISHED, detail=self._events.counts(batch_id))
        return result

    def _send(self, note, provinces, batch_id: str, result: DispatchResult) -> None:
        number = note.note_number
        try:
            payload = to_shipment_payload(note, provinces)
        except ValueError as exc:
            self._repository.mark_rejected(number, str(exc))
            self._events.add(batch_id, EventType.REJECTED, number, {"reason": str(exc)})
            result.rejected += 1
            return

        response = self._client.create_shipment(payload).body
        match response:
            case ShipmentCreatedResponse():
                self._repository.mark_sent(number, response.tracking_id)
                self._events.add(
                    batch_id, EventType.SENT, number, {"tracking_id": response.tracking_id}
                )
                result.sent += 1
            case DuplicateShipmentResponse():
                # Created by an earlier run or by a request whose answer we lost.
                self._repository.mark_sent(number, response.tracking_id)
                self._events.add(
                    batch_id,
                    EventType.ALREADY_EXISTED,
                    number,
                    {"tracking_id": response.tracking_id},
                )
                result.sent += 1
                result.already_existed += 1
            case ValidationErrorResponse():
                details = [d.model_dump() for d in response.details]
                reason = "; ".join(f"{d['field']}: {d['message']}" for d in details)
                self._repository.mark_rejected(number, reason)
                self._events.add(batch_id, EventType.REJECTED, number, {"errors": details})
                result.rejected += 1
            case ErrorResponse():
                self._repository.mark_failed(number, response.error)
                self._events.add(
                    batch_id,
                    EventType.FAILED,
                    number,
                    {"error": response.error, "message": response.message},
                )
                result.failed += 1

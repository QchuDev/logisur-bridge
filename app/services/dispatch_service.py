from pydantic import BaseModel

from app.clients.expreso_client import ExpresoClient
from app.domain.dto import (
    DuplicateShipmentResponse,
    ErrorResponse,
    ShipmentCreatedResponse,
    ValidationErrorResponse,
)
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.transform import to_shipment_payload


class DispatchResult(BaseModel):
    pending: int = 0  # notes taken in this run
    sent: int = 0  # created in Expreso
    already_existed: int = 0  # Expreso already had it (409); counted as sent too
    rejected: int = 0  # Expreso refused the data; will not be retried
    failed: int = 0  # Expreso kept failing; stays pending for the next run


class DispatchService:
    def __init__(self, repository: DeliveryNoteRepository, client: ExpresoClient):
        self._repository = repository
        self._client = client

    def dispatch(self) -> DispatchResult:
        """Sends every PENDING note to Expreso and records what happened to each."""
        notes = self._repository.get_pending()
        result = DispatchResult(pending=len(notes))
        if not notes:
            return result
        provinces = self._client.get_provinces()
        for note in notes:
            try:
                payload = to_shipment_payload(note, provinces)
            except ValueError as exc:
                self._repository.mark_rejected(note.note_number, str(exc))
                result.rejected += 1
                continue

            response = self._client.create_shipment(payload)
            match response:
                case ShipmentCreatedResponse():
                    self._repository.mark_sent(note.note_number, response.tracking_id)
                    result.sent += 1
                case DuplicateShipmentResponse():
                    # Created by an earlier run or by a request whose answer we lost.
                    self._repository.mark_sent(note.note_number, response.tracking_id)
                    result.sent += 1
                    result.already_existed += 1
                case ValidationErrorResponse():
                    details = "; ".join(f"{d.field}: {d.message}" for d in response.details)
                    self._repository.mark_rejected(note.note_number, details)
                    result.rejected += 1
                case ErrorResponse():
                    self._repository.mark_failed(note.note_number, response.error)
                    result.failed += 1
        return result

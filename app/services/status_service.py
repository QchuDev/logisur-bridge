from app.domain.dto import ErrorResponse
from app.domain.results import ShipmentState
from app.repositories.delivery_note_repository import DeliveryNoteRepository
from app.services.ports import ShipmentGateway


class StatusService:
    def __init__(self, repository: DeliveryNoteRepository, client: ShipmentGateway):
        self._repository = repository
        self._client = client

    def list_states(self) -> list[ShipmentState]:
        """Asks Expreso where each sent note is. Read-only: nothing is stored.

        If Expreso cannot answer for one note, that note carries the `error`
        and the others are still returned.
        """
        states = []
        for note_number, tracking_id in self._repository.get_sent():
            response = self._client.get_shipment_status(tracking_id).body
            if isinstance(response, ErrorResponse):
                states.append(
                    ShipmentState(note_number=note_number, tracking_id=tracking_id, error=response.error)
                )
            else:
                states.append(
                    ShipmentState(
                        note_number=note_number,
                        tracking_id=tracking_id,
                        status=response.status,
                        estimated_delivery=response.estimated_delivery,
                    )
                )
        return states

from pydantic import BaseModel, ValidationError

from app.carrier_matching import is_same_carrier
from app.domain.delivery_note import DeliveryNoteInput
from app.repositories.delivery_note_repository import DeliveryNoteRepository


class LoadResult(BaseModel):
    received: int = 0
    other_carrier: int = 0  # not Expreso Andino, ignored
    invalid: int = 0  # Expreso Andino but breaks a business rule, not stored
    duplicates: int = 0  # already stored, not stored again
    stored: int = 0


class DeliveryNoteService:
    def __init__(self, repository: DeliveryNoteRepository):
        self._repository = repository

    def load(self, inputs: list[DeliveryNoteInput]) -> LoadResult:
        """Keeps the Expreso Andino notes that pass validation and stores them.

        Running it again with the same notes does not store anything twice.
        """
        result = LoadResult(received=len(inputs))
        for item in inputs:
            
            if not is_same_carrier(item.carrier):
                result.other_carrier += 1
                continue
            
            try:
                note = item.to_delivery_note()
            except ValidationError:
                result.invalid += 1
                continue

            if self._repository.add(note):
                result.stored += 1
            else:
                result.duplicates += 1
        
        return result

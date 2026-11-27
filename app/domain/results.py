from pydantic import BaseModel


class LoadResult(BaseModel):
    batch_id: str
    received: int = 0
    other_carrier: int = 0  # not Expreso Andino, ignored
    invalid: int = 0  # Expreso Andino but breaks a business rule, not stored
    duplicates: int = 0  # already stored, not stored again
    stored: int = 0


class DispatchResult(BaseModel):
    batch_id: str
    pending: int = 0  # notes taken in this run
    sent: int = 0  # created in Expreso
    already_existed: int = 0  # Expreso already had it (409); counted as sent too
    rejected: int = 0  # Expreso refused the data; will not be retried
    failed: int = 0  # Expreso kept failing; stays pending for the next run

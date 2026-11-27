class ExpresoUnavailableError(Exception):
    """Expreso could not be reached or kept failing after the retries."""


class BatchNotFoundError(Exception):
    """No event exists for the given batch_id."""


class BatchAlreadyFinishedError(Exception):
    """The batch already has its BATCH_FINISHED event."""

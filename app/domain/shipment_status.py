from enum import StrEnum


class ExpresoShipmentStatus(StrEnum):
    """The states of a shipment, as Expreso Andino reports them."""

    CREATED = "CREATED"
    IN_TRANSIT = "IN_TRANSIT"
    DELIVERED = "DELIVERED"
    EXCEPTION = "EXCEPTION"

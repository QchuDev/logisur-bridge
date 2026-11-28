from app.adapters.expreso.mapper import to_shipment_payload
from app.domain.shipment_status import ExpresoShipmentStatus
from tests.helpers import PROVINCES, call_result

ETA = "2026-10-02"


def created_result(ref: str, attempts: int = 1):
    return call_result(
        201, {"tracking_id": f"AND-{ref}", "external_ref": ref}, attempts=attempts
    )


def status_result(tracking_id: str, status=ExpresoShipmentStatus.IN_TRANSIT, eta: str = ETA):
    return call_result(
        200,
        {
            "tracking_id": tracking_id,
            "external_ref": tracking_id.removeprefix("AND-"),
            "status": status.value,
            "estimated_delivery": eta,
        },
    )


class FakeGateway:
    """Behaves like Expreso: a reference that was already created answers 409.

    `create_overrides` and `status_overrides` force the answer for one reference or
    tracking_id. An override that is an Exception is raised.
    """

    def __init__(self, provinces=None, create_overrides=None, status_overrides=None):
        self.provinces_result = provinces or call_result(200, {"provinces": PROVINCES})
        self.create_overrides = create_overrides or {}
        self.status_overrides = status_overrides or {}
        self.created: dict[str, str] = {}  # external_ref -> tracking_id
        self.provinces_calls = 0
        self.payloads: list[dict] = []
        self.status_asked: list[str] = []

    def get_provinces(self):
        self.provinces_calls += 1
        return self.provinces_result

    def build_payload(self, note, provinces):
        return to_shipment_payload(note, provinces)

    def create_shipment(self, payload: dict):
        self.payloads.append(payload)
        ref = payload["external_ref"]
        if ref in self.create_overrides:
            return self._answer(self.create_overrides[ref])
        if ref in self.created:
            return call_result(409, {"error": "duplicate", "tracking_id": self.created[ref]})
        result = created_result(ref)
        self.created[ref] = result.body["tracking_id"]
        return result

    def get_shipment_status(self, tracking_id: str):
        self.status_asked.append(tracking_id)
        if tracking_id in self.status_overrides:
            return self._answer(self.status_overrides[tracking_id])
        return status_result(tracking_id)

    @staticmethod
    def _answer(answer):
        if isinstance(answer, Exception):
            raise answer
        return answer

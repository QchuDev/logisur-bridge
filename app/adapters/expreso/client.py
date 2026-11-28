import time
from collections.abc import Callable

import httpx

from app.adapters.expreso.mapper import to_shipment_payload
from app.config.rules import RETRYABLE_STATUS
from app.domain.delivery_note import DeliveryNote
from app.domain.shipment_status import ExpresoShipmentStatus
from app.services.ports import CallResult

# What a call expects from the answer: HTTP status -> does the body have what we need?
Check = Callable[[dict], bool]
_PROVINCES: dict[int, Check] = {200: lambda b: isinstance(b.get("provinces"), list)}
_CREATED: dict[int, Check] = {
    201: lambda b: isinstance(b.get("tracking_id"), str),
    409: lambda b: isinstance(b.get("tracking_id"), str),
    422: lambda b: isinstance(b.get("error"), str),
}
def _is_status(body: dict) -> bool:
    status = body.get("status")
    return isinstance(status, str) and status in {s.value for s in ExpresoShipmentStatus}


_STATUS: dict[int, Check] = {200: _is_status}


class ExpresoClient:
    """HTTP client of the Expreso Andino API. Implements `ShipmentGateway`.

    Retries 500, 503 and connection errors with backoff. No method raises for an
    HTTP error: the status, the attempts and the raw answer come back in a `CallResult`.
    Whoever creates the client closes it.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout: float,
        max_attempts: int,
        backoff_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ):
        self._http = httpx.Client(
            base_url=base_url,
            headers={"X-Api-Key": api_key},
            timeout=timeout,
            transport=transport,
        )
        self._max_attempts = max_attempts
        self._backoff_seconds = backoff_seconds

    def close(self) -> None:
        self._http.close()

    def get_provinces(self) -> CallResult:
        """GET /v1/provinces."""
        return self._call("GET", "/v1/provinces", _PROVINCES)

    def build_payload(self, note: DeliveryNote, provinces: list[str]) -> dict:
        """The body of POST /v1/shipments for a note. Raises `UnknownProvince`."""
        return to_shipment_payload(note, provinces)

    def create_shipment(self, payload: dict) -> CallResult:
        """POST /v1/shipments."""
        return self._call("POST", "/v1/shipments", _CREATED, json=payload)

    def get_shipment_status(self, tracking_id: str) -> CallResult:
        """GET /v1/shipments/{tracking_id}."""
        return self._call("GET", f"/v1/shipments/{tracking_id}", _STATUS)

    def _call(self, method: str, path: str, expected: dict[int, Check], **kwargs) -> CallResult:
        response: httpx.Response | None = None
        error: str | None = "no_attempt"
        attempts = 0
        for attempt in range(self._max_attempts):
            if attempt:
                time.sleep(self._backoff_seconds * 2 ** (attempt - 1))
            attempts += 1
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.HTTPError:
                response, error = None, "connection_error"
                continue
            error = None
            if response.status_code not in RETRYABLE_STATUS:
                break

        if response is None:
            return CallResult(http_status=None, attempts=attempts, body=None, error=error)
        return self._read(response, attempts, expected)

    @staticmethod
    def _read(response: httpx.Response, attempts: int, expected: dict[int, Check]) -> CallResult:
        status = response.status_code
        try:
            parsed = response.json()
        except ValueError:
            return CallResult(status, attempts, None, error=f"http_{status}")

        body = parsed if isinstance(parsed, dict) else None
        check = expected.get(status)
        if check is not None:
            ok = body is not None and check(body)
            return CallResult(status, attempts, body, error=None if ok else "unexpected_response")
        reason = (body or {}).get("error")
        if not isinstance(reason, str):
            reason = "unexpected_response"
        return CallResult(status, attempts, body, error=reason)

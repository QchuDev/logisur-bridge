import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from pydantic import ValidationError

from app.config import get_settings
from app.domain.dto import (
    ApiResult,
    DuplicateShipmentResponse,
    ErrorResponse,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ShipmentStatusResponse,
    ValidationErrorResponse,
)
from app.services.ports import CreateShipmentBody

RETRYABLE_STATUS = {500, 503}


@dataclass(frozen=True)
class _Sent:
    """The outcome of sending a request, retries included."""

    response: httpx.Response | None  # the last response, None if the last attempt had none
    error: ErrorResponse | None  # set when there was no response
    attempts: int


class ExpresoClient:
    """HTTP client of the Expreso Andino API. Implements `ShipmentGateway`.

    Retries 500, 503 and connection errors with backoff. No method raises for an
    HTTP error: the interpreted body, the HTTP status, the attempts and the raw
    answer come back in an `ApiResult`.
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        max_attempts: int = 3,
        backoff_seconds: float = 0.5,
        transport: httpx.BaseTransport | None = None,
    ):
        settings = get_settings()
        self._http = httpx.Client(
            base_url=base_url or settings.expreso_base_url,
            headers={"X-Api-Key": api_key or settings.expreso_api_key},
            timeout=10.0,
            transport=transport,
        )
        self._max_attempts = max_attempts
        self._backoff_seconds = backoff_seconds

    def get_provinces(self) -> ApiResult[ProvincesResponse | ErrorResponse]:
        """GET /v1/provinces."""
        sent = self._send("GET", "/v1/provinces")
        return self._to_result(sent, self._parse_provinces)

    def create_shipment(self, payload: dict) -> ApiResult[CreateShipmentBody]:
        """POST /v1/shipments."""
        sent = self._send("POST", "/v1/shipments", json=payload)
        return self._to_result(sent, self._parse_created)

    def get_shipment_status(
        self, tracking_id: str
    ) -> ApiResult[ShipmentStatusResponse | ErrorResponse]:
        """GET /v1/shipments/{tracking_id}."""
        sent = self._send("GET", f"/v1/shipments/{tracking_id}")
        return self._to_result(sent, self._parse_status)

    # --- sending -------------------------------------------------------------

    def _send(self, method: str, path: str, **kwargs) -> _Sent:
        response: httpx.Response | None = None
        error: ErrorResponse | None = ErrorResponse(error="no_attempt")
        attempts = 0
        for attempt in range(self._max_attempts):
            if attempt:
                time.sleep(self._backoff_seconds * 2 ** (attempt - 1))
            attempts += 1
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.HTTPError as exc:
                response = None
                error = ErrorResponse(error="connection_error", message=str(exc))
                continue
            error = None
            if response.status_code not in RETRYABLE_STATUS:
                break
        return _Sent(response=response, error=error, attempts=attempts)

    # --- reading the answer --------------------------------------------------

    @staticmethod
    def _to_result[T](sent: _Sent, parse: Callable[[int, dict], T]) -> ApiResult[T | ErrorResponse]:
        if sent.response is None:
            return ApiResult(body=sent.error, http_status=None, attempts=sent.attempts, raw=None)

        status = sent.response.status_code
        try:
            raw = sent.response.json()
        except ValueError:
            body = ErrorResponse(error=f"http_{status}", message=sent.response.text[:200])
            return ApiResult(body=body, http_status=status, attempts=sent.attempts, raw=None)

        raw = raw if isinstance(raw, dict) else None
        try:
            body = parse(status, raw or {})
        except ValidationError as exc:
            body = ErrorResponse(error="unexpected_response", message=str(exc)[:200])
        return ApiResult(body=body, http_status=status, attempts=sent.attempts, raw=raw)

    @staticmethod
    def _parse_provinces(status: int, body: dict) -> ProvincesResponse | ErrorResponse:
        if status == 200:
            return ProvincesResponse.model_validate(body)
        return ErrorResponse.model_validate(body)

    @staticmethod
    def _parse_created(status: int, body: dict) -> CreateShipmentBody:
        if status == 201:
            return ShipmentCreatedResponse.model_validate(body)
        if status == 409:
            return DuplicateShipmentResponse.model_validate(body)
        if status == 422:
            return ValidationErrorResponse.model_validate(body)
        return ErrorResponse.model_validate(body)

    @staticmethod
    def _parse_status(status: int, body: dict) -> ShipmentStatusResponse | ErrorResponse:
        if status == 200:
            return ShipmentStatusResponse.model_validate(body)
        return ErrorResponse.model_validate(body)

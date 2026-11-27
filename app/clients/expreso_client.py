import time

import httpx

from app.config import get_settings
from app.domain.dto import (
    DuplicateShipmentResponse,
    ErrorResponse,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ShipmentStatusResponse,
    ValidationErrorResponse,
)
from app.exceptions import ExpresoUnavailableError

CreateShipmentResult = (
    ShipmentCreatedResponse | DuplicateShipmentResponse | ValidationErrorResponse | ErrorResponse
)

RETRYABLE_STATUS = {500, 503}


class ExpresoClient:
    """HTTP client of the Expreso Andino API. Retries server errors with backoff."""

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

    def get_provinces(self) -> list[str]:
        """GET /v1/provinces. Raises ExpresoUnavailableError if it cannot be read."""
        response = self._send("GET", "/v1/provinces")
        if isinstance(response, ErrorResponse) or response.status_code != 200:
            error = response.error if isinstance(response, ErrorResponse) else response.text[:200]
            raise ExpresoUnavailableError(f"cannot read provinces: {error}")
        return ProvincesResponse.model_validate(response.json()).provinces

    def get_shipment_status(self, tracking_id: str) -> ShipmentStatusResponse | ErrorResponse:
        """GET /v1/shipments/{tracking_id}. Never raises for HTTP errors."""
        response = self._send("GET", f"/v1/shipments/{tracking_id}")
        if isinstance(response, ErrorResponse):
            return response
        body = self._json(response)
        if isinstance(body, ErrorResponse):
            return body
        if response.status_code == 200:
            return ShipmentStatusResponse.model_validate(body)
        return ErrorResponse.model_validate(body)

    def create_shipment(self, payload: dict) -> CreateShipmentResult:
        """POST /v1/shipments. Always returns a DTO, never raises for HTTP errors."""
        response = self._send("POST", "/v1/shipments", json=payload)
        if isinstance(response, ErrorResponse):
            return response
        return self._parse(response)

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response | ErrorResponse:
        """Sends the request, retrying 500, 503 and connection errors with backoff.

        Returns the last response, or an ErrorResponse if there was none.
        """
        result: httpx.Response | ErrorResponse = ErrorResponse(error="no_attempt")
        for attempt in range(self._max_attempts):
            if attempt:
                time.sleep(self._backoff_seconds * 2 ** (attempt - 1))
            try:
                result = self._http.request(method, path, **kwargs)
            except httpx.HTTPError as exc:
                result = ErrorResponse(error="connection_error", message=str(exc))
                continue
            if result.status_code not in RETRYABLE_STATUS:
                return result
        return result

    @staticmethod
    def _json(response: httpx.Response) -> dict | ErrorResponse:
        try:
            return response.json()
        except ValueError:
            return ErrorResponse(error=f"http_{response.status_code}", message=response.text[:200])

    @staticmethod
    def _parse(response: httpx.Response) -> CreateShipmentResult:
        body = ExpresoClient._json(response)
        if isinstance(body, ErrorResponse):
            return body
        if response.status_code == 201:
            return ShipmentCreatedResponse.model_validate(body)
        if response.status_code == 409:
            return DuplicateShipmentResponse.model_validate(body)
        if response.status_code == 422:
            return ValidationErrorResponse.model_validate(body)
        return ErrorResponse.model_validate(body)

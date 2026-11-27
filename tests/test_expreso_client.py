import httpx
import pytest

from app.clients.expreso_client import ExpresoClient
from app.domain.dto import (
    DuplicateShipmentResponse,
    ErrorResponse,
    ExpresoShipmentStatus,
    ShipmentCreatedResponse,
    ShipmentStatusResponse,
    ValidationErrorResponse,
)
from app.exceptions import ExpresoUnavailableError

PAYLOAD = {"external_ref": "R-10000001"}


def make_client(handler, max_attempts=3) -> tuple[ExpresoClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request, len(requests))

    client = ExpresoClient(
        max_attempts=max_attempts,
        backoff_seconds=0,
        transport=httpx.MockTransport(record),
    )
    return client, requests


def test_created_shipment():
    client, requests = make_client(
        lambda r, n: httpx.Response(201, json={"tracking_id": "AND1", "external_ref": "R-10000001"})
    )

    result = client.create_shipment(PAYLOAD)

    assert result == ShipmentCreatedResponse(tracking_id="AND1", external_ref="R-10000001")
    assert len(requests) == 1
    assert requests[0].headers["X-Api-Key"] == "test-key"
    assert str(requests[0].url) == "http://expreso.test/v1/shipments"


def test_duplicate_is_returned_with_its_tracking_id_and_not_retried():
    client, requests = make_client(
        lambda r, n: httpx.Response(409, json={"error": "duplicate", "tracking_id": "AND9"})
    )

    result = client.create_shipment(PAYLOAD)

    assert result == DuplicateShipmentResponse(error="duplicate", tracking_id="AND9")
    assert len(requests) == 1


def test_validation_error_is_returned_with_details_and_not_retried():
    body = {
        "error": "validation_error",
        "details": [{"field": "packages", "message": "integer >= 1"}],
    }
    client, requests = make_client(lambda r, n: httpx.Response(422, json=body))

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result, ValidationErrorResponse)
    assert result.details[0].field == "packages"
    assert len(requests) == 1


def test_retries_503_until_it_succeeds():
    def handler(request, n):
        if n <= 2:
            return httpx.Response(503, json={"error": "service_unavailable"})
        return httpx.Response(201, json={"tracking_id": "AND1", "external_ref": "R-10000001"})

    client, requests = make_client(handler)

    assert isinstance(client.create_shipment(PAYLOAD), ShipmentCreatedResponse)
    assert len(requests) == 3


def test_500_followed_by_409_returns_the_duplicate():
    """Expreso created the shipment but answered 500: the retry finds it already there."""

    def handler(request, n):
        if n == 1:
            return httpx.Response(500, json={"error": "internal_error"})
        return httpx.Response(409, json={"error": "duplicate", "tracking_id": "AND7"})

    client, _ = make_client(handler)

    assert client.create_shipment(PAYLOAD) == DuplicateShipmentResponse(
        error="duplicate", tracking_id="AND7"
    )


def test_gives_up_after_the_maximum_attempts():
    client, requests = make_client(
        lambda r, n: httpx.Response(503, json={"error": "service_unavailable"}), max_attempts=3
    )

    result = client.create_shipment(PAYLOAD)

    assert result == ErrorResponse(error="service_unavailable")
    assert len(requests) == 3


def test_connection_errors_are_retried_and_returned_as_error():
    def handler(request, n):
        raise httpx.ConnectError("refused")

    client, requests = make_client(handler)

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result, ErrorResponse)
    assert result.error == "connection_error"
    assert len(requests) == 3


def test_unauthorized_is_an_error_and_not_retried():
    client, requests = make_client(lambda r, n: httpx.Response(401, json={"error": "unauthorized"}))

    assert client.create_shipment(PAYLOAD) == ErrorResponse(error="unauthorized")
    assert len(requests) == 1


def test_non_json_response_becomes_an_error():
    client, _ = make_client(lambda r, n: httpx.Response(502, text="<html>bad gateway</html>"))

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result, ErrorResponse)
    assert result.error == "http_502"


def test_get_provinces():
    client, requests = make_client(
        lambda r, n: httpx.Response(200, json={"provinces": ["Salta", "Jujuy"]})
    )

    assert client.get_provinces() == ["Salta", "Jujuy"]
    assert str(requests[0].url) == "http://expreso.test/v1/provinces"


def test_get_provinces_raises_when_expreso_is_unavailable():
    client, _ = make_client(lambda r, n: httpx.Response(503, json={"error": "service_unavailable"}))

    with pytest.raises(ExpresoUnavailableError):
        client.get_provinces()


# --- GET /v1/shipments/{tracking_id} -------------------------------------------

STATUS_BODY = {
    "tracking_id": "AND1",
    "external_ref": "R-10000001",
    "status": "IN_TRANSIT",
    "estimated_delivery": "2026-10-02",
}


def test_get_shipment_status():
    client, requests = make_client(lambda r, n: httpx.Response(200, json=STATUS_BODY))

    result = client.get_shipment_status("AND1")

    assert isinstance(result, ShipmentStatusResponse)
    assert result.status == ExpresoShipmentStatus.IN_TRANSIT
    assert result.estimated_delivery.isoformat() == "2026-10-02"
    assert str(requests[0].url) == "http://expreso.test/v1/shipments/AND1"


def test_unknown_tracking_id_is_an_error_and_not_retried():
    client, requests = make_client(lambda r, n: httpx.Response(404, json={"error": "not_found"}))

    assert client.get_shipment_status("AND404") == ErrorResponse(error="not_found")
    assert len(requests) == 1


def test_status_query_retries_503():
    def handler(request, n):
        if n == 1:
            return httpx.Response(503, json={"error": "service_unavailable"})
        return httpx.Response(200, json=STATUS_BODY)

    client, requests = make_client(handler)

    assert isinstance(client.get_shipment_status("AND1"), ShipmentStatusResponse)
    assert len(requests) == 2

import httpx

from app.clients.expreso_client import ExpresoClient
from app.domain.dto import (
    DuplicateShipmentResponse,
    ErrorResponse,
    ExpresoShipmentStatus,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ShipmentStatusResponse,
    ValidationErrorResponse,
)
from app.services.ports import ShipmentGateway

PAYLOAD = {"external_ref": "R-10000001"}
CREATED = {"tracking_id": "AND1", "external_ref": "R-10000001"}
UNAVAILABLE = {"error": "service_unavailable"}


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


def test_the_client_implements_the_gateway():
    assert isinstance(ExpresoClient(), ShipmentGateway)


# --- POST /v1/shipments --------------------------------------------------------


def test_created_shipment_with_its_http_status_and_raw_answer():
    client, requests = make_client(lambda r, n: httpx.Response(201, json=CREATED))

    result = client.create_shipment(PAYLOAD)

    assert result.body == ShipmentCreatedResponse(tracking_id="AND1", external_ref="R-10000001")
    assert result.http_status == 201
    assert result.attempts == 1
    assert result.raw == CREATED
    assert len(requests) == 1
    assert requests[0].headers["X-Api-Key"] == "test-key"
    assert str(requests[0].url) == "http://expreso.test/v1/shipments"


def test_duplicate_keeps_its_tracking_id_and_is_not_retried():
    raw = {"error": "duplicate", "tracking_id": "AND9"}
    client, requests = make_client(lambda r, n: httpx.Response(409, json=raw))

    result = client.create_shipment(PAYLOAD)

    assert result.body == DuplicateShipmentResponse(error="duplicate", tracking_id="AND9")
    assert (result.http_status, result.attempts, result.raw) == (409, 1, raw)
    assert len(requests) == 1


def test_validation_error_keeps_the_details_and_is_not_retried():
    raw = {
        "error": "validation_error",
        "details": [{"field": "packages", "message": "integer >= 1"}],
    }
    client, requests = make_client(lambda r, n: httpx.Response(422, json=raw))

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result.body, ValidationErrorResponse)
    assert result.body.details[0].field == "packages"
    assert (result.http_status, result.attempts, result.raw) == (422, 1, raw)
    assert len(requests) == 1


def test_retries_503_until_it_succeeds_and_counts_the_attempts():
    def handler(request, n):
        if n <= 2:
            return httpx.Response(503, json=UNAVAILABLE)
        return httpx.Response(201, json=CREATED)

    client, requests = make_client(handler)

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result.body, ShipmentCreatedResponse)
    assert (result.http_status, result.attempts) == (201, 3)
    assert len(requests) == 3


def test_500_followed_by_409_returns_the_duplicate():
    """Expreso created the shipment but answered 500: the retry finds it already there."""

    def handler(request, n):
        if n == 1:
            return httpx.Response(500, json={"error": "internal_error"})
        return httpx.Response(409, json={"error": "duplicate", "tracking_id": "AND7"})

    client, _ = make_client(handler)

    result = client.create_shipment(PAYLOAD)

    assert result.body == DuplicateShipmentResponse(error="duplicate", tracking_id="AND7")
    assert (result.http_status, result.attempts) == (409, 2)


def test_gives_up_after_the_maximum_attempts_keeping_the_last_answer():
    client, requests = make_client(
        lambda r, n: httpx.Response(503, json=UNAVAILABLE), max_attempts=3
    )

    result = client.create_shipment(PAYLOAD)

    assert result.body == ErrorResponse(error="service_unavailable")
    assert (result.http_status, result.attempts, result.raw) == (503, 3, UNAVAILABLE)
    assert len(requests) == 3


def test_connection_errors_are_retried_and_there_is_no_http_status():
    def handler(request, n):
        raise httpx.ConnectError("refused")

    client, requests = make_client(handler)

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result.body, ErrorResponse)
    assert result.body.error == "connection_error"
    assert (result.http_status, result.attempts, result.raw) == (None, 3, None)
    assert len(requests) == 3


def test_a_response_followed_by_a_connection_error_reports_no_response():
    def handler(request, n):
        if n == 1:
            return httpx.Response(503, json=UNAVAILABLE)
        raise httpx.ConnectError("refused")

    client, _ = make_client(handler, max_attempts=2)

    result = client.create_shipment(PAYLOAD)

    assert result.body.error == "connection_error"
    assert (result.http_status, result.attempts) == (None, 2)


def test_unauthorized_is_an_error_and_not_retried():
    client, requests = make_client(lambda r, n: httpx.Response(401, json={"error": "unauthorized"}))

    result = client.create_shipment(PAYLOAD)

    assert result.body == ErrorResponse(error="unauthorized")
    assert (result.http_status, result.attempts) == (401, 1)
    assert len(requests) == 1


def test_non_json_response_becomes_an_error_without_raw():
    client, _ = make_client(lambda r, n: httpx.Response(502, text="<html>bad gateway</html>"))

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result.body, ErrorResponse)
    assert result.body.error == "http_502"
    assert (result.http_status, result.raw) == (502, None)


def test_an_answer_with_an_unexpected_shape_becomes_an_error_but_keeps_the_raw():
    client, _ = make_client(lambda r, n: httpx.Response(201, json={"unexpected": True}))

    result = client.create_shipment(PAYLOAD)

    assert isinstance(result.body, ErrorResponse)
    assert result.body.error == "unexpected_response"
    assert (result.http_status, result.raw) == (201, {"unexpected": True})


def test_a_json_list_is_not_a_valid_answer():
    client, _ = make_client(lambda r, n: httpx.Response(200, json=[1, 2]))

    result = client.get_provinces()

    assert result.body.error == "unexpected_response"
    assert result.raw is None


# --- GET /v1/provinces ---------------------------------------------------------


def test_get_provinces():
    client, requests = make_client(
        lambda r, n: httpx.Response(200, json={"provinces": ["Salta", "Jujuy"]})
    )

    result = client.get_provinces()

    assert result.body == ProvincesResponse(provinces=["Salta", "Jujuy"])
    assert (result.http_status, result.attempts) == (200, 1)
    assert str(requests[0].url) == "http://expreso.test/v1/provinces"


def test_get_provinces_does_not_raise_when_expreso_is_unavailable():
    client, requests = make_client(lambda r, n: httpx.Response(503, json=UNAVAILABLE))

    result = client.get_provinces()

    assert result.body == ErrorResponse(error="service_unavailable")
    assert (result.http_status, result.attempts) == (503, 3)
    assert len(requests) == 3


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

    assert isinstance(result.body, ShipmentStatusResponse)
    assert result.body.status == ExpresoShipmentStatus.IN_TRANSIT
    assert result.body.estimated_delivery.isoformat() == "2026-10-02"
    assert (result.http_status, result.attempts, result.raw) == (200, 1, STATUS_BODY)
    assert str(requests[0].url) == "http://expreso.test/v1/shipments/AND1"


def test_unknown_tracking_id_is_an_error_and_not_retried():
    client, requests = make_client(lambda r, n: httpx.Response(404, json={"error": "not_found"}))

    result = client.get_shipment_status("AND404")

    assert result.body == ErrorResponse(error="not_found")
    assert (result.http_status, result.attempts) == (404, 1)
    assert len(requests) == 1


def test_status_query_retries_503():
    def handler(request, n):
        if n == 1:
            return httpx.Response(503, json=UNAVAILABLE)
        return httpx.Response(200, json=STATUS_BODY)

    client, requests = make_client(handler)

    result = client.get_shipment_status("AND1")

    assert isinstance(result.body, ShipmentStatusResponse)
    assert (result.http_status, result.attempts) == (200, 2)
    assert len(requests) == 2

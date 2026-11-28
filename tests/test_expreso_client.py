import httpx
import pytest

from app.adapters.expreso.client import ExpresoClient

PAYLOAD = {"external_ref": "R-10000001"}
CREATED = {"tracking_id": "AND1", "external_ref": "R-10000001"}
DUPLICATE = {"error": "duplicate", "tracking_id": "AND9"}
UNAVAILABLE = {"error": "service_unavailable"}
STATUS_BODY = {
    "tracking_id": "AND1",
    "external_ref": "R-10000001",
    "status": "IN_TRANSIT",
    "estimated_delivery": "2026-10-02",
}


def make_client(handler, max_attempts=3) -> tuple[ExpresoClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request, len(requests))

    client = ExpresoClient(
        base_url="http://expreso.test",
        api_key="test-key",
        timeout=10.0,
        max_attempts=max_attempts,
        backoff_seconds=0,
        transport=httpx.MockTransport(record),
    )
    return client, requests


# --- the three calls ---------------------------------------------------------------


def test_each_call_goes_to_its_url_with_the_api_key_and_returns_the_raw_answer():
    answers = {
        "/v1/provinces": (200, {"provinces": ["Salta"]}),
        "/v1/shipments": (201, CREATED),
        "/v1/shipments/AND1": (200, STATUS_BODY),
    }
    client, requests = make_client(
        lambda r, n: httpx.Response(answers[r.url.path][0], json=answers[r.url.path][1])
    )

    results = [
        client.get_provinces(),
        client.create_shipment(PAYLOAD),
        client.get_shipment_status("AND1"),
    ]

    assert [r.body for r in results] == [answers[p][1] for p in answers]
    assert [(r.http_status, r.attempts, r.error) for r in results] == [
        (200, 1, None), (201, 1, None), (200, 1, None),
    ]
    assert [(r.method, r.url.path) for r in requests] == [
        ("GET", "/v1/provinces"), ("POST", "/v1/shipments"), ("GET", "/v1/shipments/AND1"),
    ]
    assert all(r.headers["X-Api-Key"] == "test-key" for r in requests)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (409, DUPLICATE, None),  # 409 and 422 are answers `create_shipment` expects
        (422, {"error": "validation_error", "details": [{"field": "packages", "message": "x"}]}, None),
        (401, {"error": "unauthorized"}, "unauthorized"),
        (404, {"error": "not_found"}, "not_found"),
    ],
)
def test_answers_that_are_not_server_errors_are_not_retried(status, body, error):
    client, requests = make_client(lambda r, n: httpx.Response(status, json=body))

    result = client.create_shipment(PAYLOAD)

    assert (result.http_status, result.attempts, result.body, result.error) == (status, 1, body, error)
    assert len(requests) == 1


# --- retries -------------------------------------------------------------------------


def test_retries_503_until_it_succeeds_and_counts_the_attempts():
    client, requests = make_client(
        lambda r, n: httpx.Response(503, json=UNAVAILABLE) if n <= 2 else httpx.Response(201, json=CREATED)
    )

    result = client.create_shipment(PAYLOAD)

    assert (result.http_status, result.attempts, result.error) == (201, 3, None)
    assert len(requests) == 3


def test_500_followed_by_409_returns_the_duplicate():
    """Expreso created the shipment but answered 500: the retry finds it already there."""
    client, _ = make_client(
        lambda r, n: httpx.Response(500, json={"error": "internal_error"})
        if n == 1 else httpx.Response(409, json=DUPLICATE)
    )

    result = client.create_shipment(PAYLOAD)

    assert (result.http_status, result.attempts, result.body) == (409, 2, DUPLICATE)


def test_gives_up_after_the_maximum_attempts_keeping_the_last_answer():
    client, requests = make_client(lambda r, n: httpx.Response(503, json=UNAVAILABLE))

    result = client.create_shipment(PAYLOAD)

    assert (result.http_status, result.attempts, result.body) == (503, 3, UNAVAILABLE)
    assert result.error == "service_unavailable"
    assert len(requests) == 3


def test_connection_errors_are_retried_and_there_is_no_http_status():
    def refuse(request, n):
        raise httpx.ConnectError("refused")

    client, requests = make_client(refuse)

    result = client.create_shipment(PAYLOAD)

    assert (result.http_status, result.attempts, result.body) == (None, 3, None)
    assert result.error == "connection_error"
    assert len(requests) == 3


def test_a_response_followed_by_a_connection_error_reports_no_response():
    def handler(request, n):
        if n == 1:
            return httpx.Response(503, json=UNAVAILABLE)
        raise httpx.ConnectError("refused")

    client, _ = make_client(handler, max_attempts=2)

    result = client.create_shipment(PAYLOAD)

    assert (result.http_status, result.attempts, result.error) == (None, 2, "connection_error")


# --- answers that are not what the call needs --------------------------------------------


def test_a_response_that_is_not_json_is_an_error_without_a_body():
    client, _ = make_client(lambda r, n: httpx.Response(502, text="<html>bad gateway</html>"))

    result = client.create_shipment(PAYLOAD)

    assert (result.http_status, result.body, result.error) == (502, None, "http_502")


@pytest.mark.parametrize(
    ("call", "status", "body"),
    [
        ("create_shipment", 201, {"unexpected": True}),  # no tracking_id
        ("create_shipment", 409, {"error": "duplicate"}),  # no tracking_id
        ("create_shipment", 422, {"details": []}),  # no error
        ("create_shipment", 500, {"unexpected": True}),  # an error answer without `error`
        ("get_provinces", 200, {"provinces": "Salta"}),  # not a list
        ("get_provinces", 200, [1, 2]),  # JSON, but not an object
        ("get_shipment_status", 200, {**STATUS_BODY, "status": "LOST"}),  # a status we do not know
        ("get_shipment_status", 200, {**STATUS_BODY, "status": ["IN_TRANSIT"]}),
    ],
)
def test_an_answer_with_an_unexpected_shape_is_an_error_but_keeps_its_status(call, status, body):
    client, _ = make_client(lambda r, n: httpx.Response(status, json=body), max_attempts=1)
    args = ("AND1",) if call == "get_shipment_status" else ()
    args = (PAYLOAD,) if call == "create_shipment" else args

    result = getattr(client, call)(*args)

    assert (result.http_status, result.error) == (status, "unexpected_response")
    assert result.body == (body if isinstance(body, dict) else None)

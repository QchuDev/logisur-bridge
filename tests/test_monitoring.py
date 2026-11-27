"""What the monitor reads: shipments, events, batches and the refresh."""
import pytest

from app.domain.dto import ErrorResponse, ExpresoShipmentStatus
from app.domain.event import EventType, IgnoredDetail, NewEvent
from app.services.shipment_service import ShipmentService
from tests.fakes import FakeGateway, status_result
from tests.helpers import api_result, make_input, raw_note


def submit(service: ShipmentService, *numbers: str, **changes):
    return service.submit([make_input(nro_remito=n, **changes) for n in numbers])


# --- the repository --------------------------------------------------------------


def test_current_states_keeps_only_the_latest_status_of_each_shipment(events):
    gateway = FakeGateway()
    service = ShipmentService(gateway, events)
    submit(service, "R-10000001", "R-10000002")

    gateway.status_overrides["AND-R-10000001"] = status_result(
        "AND-R-10000001", ExpresoShipmentStatus.DELIVERED
    )
    service.refresh()

    states = {e.note_number: e.shipment_status for e in events.current_states()}
    assert states == {
        "R-10000001": ExpresoShipmentStatus.DELIVERED,
        "R-10000002": ExpresoShipmentStatus.IN_TRANSIT,
    }


def test_known_shipments_includes_the_ones_that_already_existed_and_skips_the_rest(events):
    failed = api_result(ErrorResponse(error="service_unavailable"), http_status=503, attempts=3)
    gateway = FakeGateway(create_overrides={"R-10000003": failed})
    gateway.created["R-10000002"] = "AND-OLD"
    service = ShipmentService(gateway, events)

    submit(service, "R-10000001", "R-10000002", "R-10000003")
    submit(service, "R-10000001")  # a second time: ALREADY_EXISTED, same tracking_id

    assert events.known_shipments() == [("AND-R-10000001", "R-10000001"), ("AND-OLD", "R-10000002")]


def test_list_events_filters_and_orders_newest_first(events):
    service = ShipmentService(FakeGateway(), events)
    service.submit([make_input(nro_remito="R-10000001"), make_input(bultos=0)])
    second = service.submit([make_input(nro_remito="R-10000002")])

    ids = [e.id for e in events.list_events()]
    assert ids == sorted(ids, reverse=True)
    assert {e.batch_id for e in events.list_events(batch_id=second.batch_id)} == {second.batch_id}
    assert [e.note_number for e in events.list_events(type="INVALID")] == ["R-10000001"]
    assert len(events.list_events(note_number="R-10000002")) == 2  # SENT and STATUS_CHECKED
    assert len(events.list_events(tracking_id="AND-R-10000002", type="SENT")) == 1


def test_list_events_paginates(events):
    ShipmentService(FakeGateway(), events).submit([make_input()])  # 3 events

    page_1 = events.list_events(limit=2)
    page_2 = events.list_events(limit=2, offset=2)

    assert (len(page_1), len(page_2)) == (2, 1)
    assert {e.id for e in page_1}.isdisjoint({e.id for e in page_2})


def test_list_batches_has_counts_operation_and_open_batches(events):
    service = ShipmentService(FakeGateway(), events)
    submitted = submit(service, "R-10000001")
    refreshed = service.refresh()

    events.add_many("open", [NewEvent(type=EventType.IGNORED, detail=IgnoredDetail(carrier="x"))])

    batches = {b["batch_id"]: b for b in events.list_batches()}

    assert batches[submitted.batch_id]["operation"] == "submit"
    assert batches[submitted.batch_id]["counts"] == {"SENT": 1, "STATUS_CHECKED": 1}
    assert batches[refreshed.batch_id]["operation"] == "refresh"
    assert batches["open"]["finished"] is False
    assert batches["open"]["operation"] is None
    assert next(iter(batches)) == "open"  # newest first


# --- refresh -----------------------------------------------------------------------


def test_refresh_records_the_new_status_and_keeps_the_old_one(events):
    gateway = FakeGateway()
    service = ShipmentService(gateway, events)
    submit(service, "R-10000001")
    gateway.status_overrides["AND-R-10000001"] = status_result(
        "AND-R-10000001", ExpresoShipmentStatus.EXCEPTION
    )

    result = service.refresh()

    assert (result.checked, result.failed) == (1, 0)
    history = events.list_events(tracking_id="AND-R-10000001", type="STATUS_CHECKED")
    assert [e.shipment_status for e in history] == [
        ExpresoShipmentStatus.EXCEPTION, ExpresoShipmentStatus.IN_TRANSIT,
    ]
    assert events.is_finished(result.batch_id)
    assert events.list_by_batch(result.batch_id)[-1].detail["operation"] == "refresh"


def test_refresh_records_a_failed_check_and_goes_on(events):
    gateway = FakeGateway()
    service = ShipmentService(gateway, events)
    submit(service, "R-10000001", "R-10000002")
    gateway.status_overrides["AND-R-10000001"] = api_result(
        ErrorResponse(error="not_found"), http_status=404
    )

    result = service.refresh()

    assert (result.checked, result.failed) == (1, 1)


def test_refresh_with_no_shipments_just_closes_the_batch(events):
    result = ShipmentService(FakeGateway(), events).refresh()
    assert (result.checked, result.failed) == (0, 0)
    assert events.is_finished(result.batch_id)


# --- the endpoints -------------------------------------------------------------------


def test_get_shipments_lists_the_current_status_with_the_estimated_delivery(client, gateway):
    client.post("/shipments", json=[raw_note(nro_remito="R-10000001")])

    [shipment] = client.get("/shipments").json()

    assert shipment["note_number"] == "R-10000001"
    assert shipment["tracking_id"] == "AND-R-10000001"
    assert shipment["status"] == "IN_TRANSIT"
    assert shipment["estimated_delivery"] == "2026-10-02"
    assert shipment["checked_at"]


def test_get_shipments_can_be_filtered_by_status(client, gateway):
    client.post("/shipments", json=[raw_note(nro_remito="R-10000001"),
                                    raw_note(nro_remito="R-10000002")])
    gateway.status_overrides["AND-R-10000002"] = status_result(
        "AND-R-10000002", ExpresoShipmentStatus.EXCEPTION
    )
    client.post("/shipments/refresh")

    in_transit = client.get("/shipments", params={"status": "IN_TRANSIT"}).json()
    exceptions = client.get("/shipments", params={"status": "EXCEPTION"}).json()

    assert [s["note_number"] for s in in_transit] == ["R-10000001"]
    assert [s["note_number"] for s in exceptions] == ["R-10000002"]
    assert client.get("/shipments", params={"status": "NOPE"}).status_code == 422


def test_post_refresh_returns_the_batch_and_the_counts(client):
    client.post("/shipments", json=[raw_note()])

    body = client.post("/shipments/refresh").json()

    assert body["batch_id"]
    assert (body["checked"], body["failed"]) == (1, 0)


def test_get_events_filters_and_validates(client, sample_export):
    client.post("/shipments", json=sample_export)

    invalid = client.get("/events", params={"type": "INVALID"}).json()
    assert sorted(e["note_number"] for e in invalid) == ["R-10000477", "R-10000516", "R-10000541"]
    assert invalid[0]["detail"]["errors"]

    page = client.get("/events", params={"limit": 5}).json()
    assert len(page) == 5
    assert client.get("/events", params={"type": "NOPE"}).status_code == 422
    assert client.get("/events", params={"limit": 0}).status_code == 422


def test_get_batches_lists_the_latest_first_with_their_counts(client, sample_export):
    submitted = client.post("/shipments", json=sample_export).json()["batch_id"]
    refreshed = client.post("/shipments/refresh").json()["batch_id"]

    batches = client.get("/batches").json()

    assert [b["batch_id"] for b in batches] == [refreshed, submitted]
    assert batches[1]["operation"] == "submit"
    assert batches[1]["counts"]["SENT"] == 20
    assert batches[0]["operation"] == "refresh"
    assert batches[0]["counts"] == {"STATUS_CHECKED": 20}


@pytest.mark.parametrize("path", ["/shipments", "/batches", "/events"])
def test_reads_on_an_empty_database_return_empty_lists(client, path):
    assert client.get(path).json() == []

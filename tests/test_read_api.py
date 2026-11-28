"""The endpoints the monitor reads: shipments (filters, summary), unsent notes, log, operations."""
from datetime import UTC, date, datetime

import pytest

from app.adapters.sqlite_store import Call
from app.dependencies import business_today, get_today
from app.domain.shipment_status import ExpresoShipmentStatus as Status
from app.main import app
from tests.fakes import status_result
from tests.helpers import call_result, failure, raw_note

TODAY = date(2026, 10, 3)


def recipient(name, city, province, zip_code):
    return {"razon_social": name, "localidad": city, "provincia": province, "codigo_postal": zip_code}


@pytest.fixture
def fleet(client, gateway):
    """Five shipments, and today is 3 October 2026.

    A in transit since long ago (late) · B in exception, express · C delivered ·
    D created, not due yet · E whose status could not be read.
    """
    app.dependency_overrides[get_today] = lambda: TODAY
    gateway.status_overrides.update(
        {
            "AND-R-10000002": status_result("AND-R-10000002", Status.EXCEPTION, eta="2026-10-05"),
            "AND-R-10000003": status_result("AND-R-10000003", Status.DELIVERED, eta="2026-09-30"),
            "AND-R-10000004": status_result("AND-R-10000004", Status.CREATED, eta="2026-10-10"),
            "AND-R-10000005": failure(503, "service_unavailable", attempts=3),
        }
    )
    notes = [
        raw_note(nro_remito="R-10000001"),  # Ferretería El Tornillo, Córdoba, 5000
        raw_note(nro_remito="R-10000002", servicio="URGENTE",
                 destinatario=recipient("Corralón Sur", "Rosario", "Santa Fe", "2000")),
        raw_note(nro_remito="R-10000003",
                 destinatario=recipient("Distribuidora Ñandú", "La Plata", "Buenos Aires", "1900")),
        raw_note(nro_remito="R-10000004",
                 destinatario=recipient("Kiosco Central", "Córdoba", "Córdoba", "5000")),
        raw_note(nro_remito="R-10000005",
                 destinatario=recipient("Almacén Norte", "Tafí Viejo", "Tucumán", "4103")),
    ]
    assert client.post("/shipments", json=notes).json()["sent"] == 5


def notes_of(client, **params) -> list[str]:
    response = client.get("/shipments", params=params)
    assert response.status_code == 200
    return [s["note_number"] for s in response.json()["items"]]


# --- GET /shipments --------------------------------------------------------------------


def test_a_shipment_has_what_we_sent_its_status_and_whether_it_is_late(client, fleet):
    items = {s["note_number"]: s for s in client.get("/shipments").json()["items"]}

    a = items["R-10000001"]
    assert (a["recipient_name"], a["city"], a["province"], a["zip_code"]) == (
        "Ferretería El Tornillo", "Córdoba", "Córdoba", "5000"
    )
    assert (a["service"], a["packages"], a["weight_kg"], a["declared_value"]) == (
        "standard", 2, 82.9, 1500.5
    )
    assert (a["status"], a["estimated_delivery"], a["late"]) == ("IN_TRANSIT", "2026-10-02", True)
    assert a["checked_at"] and a["created_at"] and a["tracking_id"] == "AND-R-10000001"
    e = items["R-10000005"]
    assert (e["status"], e["estimated_delivery"], e["checked_at"], e["late"]) == (None, None, None, False)
    assert {n: s["late"] for n, s in items.items()} == {
        "R-10000001": True, "R-10000002": False, "R-10000003": False,
        "R-10000004": False, "R-10000005": False,
    }


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"status": "EXCEPTION"}, ["R-10000002"]),
        ({"status": ["EXCEPTION", "DELIVERED"]}, ["R-10000002", "R-10000003"]),
        ({"province": ["Córdoba", "Tucumán"]}, ["R-10000001", "R-10000004", "R-10000005"]),
        ({"service": "express"}, ["R-10000002"]),
        ({"late": "true"}, ["R-10000001"]),
        ({"late": "false"}, ["R-10000002", "R-10000003", "R-10000004", "R-10000005"]),
        ({"attention": "true"}, ["R-10000001", "R-10000002"]),  # late, and in exception
        ({"attention": "false"}, ["R-10000003", "R-10000004", "R-10000005"]),
        ({"status": "IN_TRANSIT", "province": "Córdoba"}, ["R-10000001"]),
        ({"status": "IN_TRANSIT", "province": "Córdoba", "late": "false"}, []),
        ({"province": "Atlantis"}, []),
    ],
)
def test_the_filters(client, fleet, params, expected):
    assert sorted(notes_of(client, **params)) == expected


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("nandu", ["R-10000003"]),  # no accents, any case: Ñandú
        ("ROSARIO", ["R-10000002"]),
        ("cordoba", ["R-10000001", "R-10000004"]),  # in the city of two, the province of both
        ("R-10000004", ["R-10000004"]),
        ("and-r-10000001", ["R-10000001"]),  # the tracking id
        ("4103", ["R-10000005"]),  # the zip code
        ("  kiosco  ", ["R-10000004"]),
        ("%", []),  # a symbol, not a wildcard
        ("", ["R-10000001", "R-10000002", "R-10000003", "R-10000004", "R-10000005"]),
    ],
)
def test_the_search_ignores_case_and_accents(client, fleet, q, expected):
    assert sorted(notes_of(client, q=q)) == expected


def test_sorting_and_pages_with_the_total(client, fleet):
    assert notes_of(client) == ["R-10000005", "R-10000004", "R-10000003", "R-10000002", "R-10000001"]
    assert notes_of(client, sort="note_number") == [f"R-1000000{n}" for n in range(1, 6)]
    assert notes_of(client, sort="-province", limit=2) == ["R-10000005", "R-10000002"]
    by_date = notes_of(client, sort="estimated_delivery")
    assert by_date[0] == "R-10000005"  # no date yet: first when ascending
    assert by_date[1:] == ["R-10000003", "R-10000001", "R-10000002", "R-10000004"]

    page = client.get("/shipments", params={"sort": "note_number", "limit": 2, "offset": 2}).json()
    assert [s["note_number"] for s in page["items"]] == ["R-10000003", "R-10000004"]
    assert page["total"] == 5  # all of them, not the page
    filtered = client.get("/shipments", params={"province": "Córdoba", "limit": 1}).json()
    assert (len(filtered["items"]), filtered["total"]) == (1, 2)


@pytest.mark.parametrize(
    "params",
    [{"sort": "recipient_name"}, {"sort": "status; drop table shipments"}, {"limit": 0},
     {"limit": 201}, {"offset": -1}, {"status": "NOPE"}, {"late": "maybe"}],
)
def test_a_wrong_parameter_is_a_422(client, params):
    assert client.get("/shipments", params=params).status_code == 422


def test_a_shipment_is_late_the_day_after_its_estimated_delivery_and_not_before(client, gateway):
    gateway.status_overrides["AND-R-10000001"] = status_result("AND-R-10000001", eta="2026-10-01")
    client.post("/shipments", json=[raw_note(nro_remito="R-10000001")])

    for today, late in ((date(2026, 9, 30), False), (date(2026, 10, 1), False), (date(2026, 10, 2), True)):
        app.dependency_overrides[get_today] = lambda today=today: today
        assert client.get("/shipments").json()["items"][0]["late"] is late


def test_today_is_the_day_in_argentina_not_the_one_of_the_server():
    assert business_today(datetime(2026, 10, 2, 2, 59, 59, tzinfo=UTC)) == date(2026, 10, 1)  # 23:59:59
    assert business_today(datetime(2026, 10, 2, 3, 0, 0, tzinfo=UTC)) == date(2026, 10, 2)  # 00:00:00


# --- GET /shipments/summary ------------------------------------------------------------


def test_the_summary(client, fleet):
    assert client.get("/shipments/summary").json() == {
        "total": 5,
        "by_status": {"CREATED": 1, "IN_TRANSIT": 1, "DELIVERED": 1, "EXCEPTION": 1, "unchecked": 1},
        "late": 1,
        "attention": 2,
        "provinces": ["Buenos Aires", "Córdoba", "Santa Fe", "Tucumán"],
        "services": ["express", "standard"],
    }


def test_the_summary_of_nothing(client):
    summary = client.get("/shipments/summary").json()
    assert (summary["total"], summary["late"], summary["provinces"]) == (0, 0, [])
    assert set(summary["by_status"]) == {"CREATED", "IN_TRANSIT", "DELIVERED", "EXCEPTION", "unchecked"}


# --- GET /unsent -----------------------------------------------------------------------


def test_unsent_are_the_notes_whose_last_attempt_failed_and_have_no_shipment(client, gateway):
    gateway.create_overrides["R-10000001"] = call_result(
        422,
        {"error": "validation_error",
         "details": [{"field": "recipient.zip_code", "message": "required"}]},
    )
    gateway.create_overrides["R-10000002"] = failure(503, "service_unavailable", attempts=3)
    gateway.create_overrides["R-10000003"] = failure(None, "connection_error", attempts=3)
    notes = [raw_note(nro_remito=f"R-1000000{n}") for n in range(1, 5)]  # the 4th works

    batch_id = client.post("/shipments", json=notes).json()["batch_id"]
    body = client.get("/unsent").json()

    assert body["total"] == 3
    third, second, first = body["items"]  # newest first
    assert (first["note_number"], first["http_status"], first["reason"]) == ("R-10000001", 422, "validation_error")
    assert [(e["field"], e["message"]) for e in first["errors"]] == [("recipient.zip_code", "required")]
    assert first["recipient_name"] == "Ferretería El Tornillo" and first["batch_id"] == batch_id
    assert (second["http_status"], second["attempts"], second["reason"], second["errors"]) == (
        503, 3, "service_unavailable", []
    )
    assert (third["http_status"], third["reason"]) == (None, "connection_error")

    del gateway.create_overrides["R-10000001"]  # it is created the next time, and stops being unsent
    client.post("/shipments", json=notes)
    assert [n["note_number"] for n in client.get("/unsent").json()["items"]] == ["R-10000003", "R-10000002"]


def test_unsent_shows_the_last_attempt_of_a_note_and_pages(client, gateway):
    gateway.create_overrides["R-10000001"] = failure(503, "service_unavailable", attempts=3)
    notes = [raw_note(nro_remito="R-10000001"), raw_note(nro_remito="R-10000002")]
    gateway.create_overrides["R-10000002"] = failure(503, "service_unavailable", attempts=3)
    client.post("/shipments", json=notes)
    gateway.create_overrides["R-10000001"] = failure(500, "internal_error", attempts=3)
    client.post("/shipments", json=notes[:1])

    page = client.get("/unsent", params={"limit": 1}).json()
    assert page["total"] == 2  # two notes, not three attempts
    assert (page["items"][0]["note_number"], page["items"][0]["reason"]) == ("R-10000001", "internal_error")
    assert client.get("/unsent", params={"limit": 1, "offset": 1}).json()["items"][0]["note_number"] == "R-10000002"


def test_nothing_is_unsent_when_everything_worked(client, fleet):
    assert client.get("/unsent").json() == {"items": [], "total": 0}


# --- GET /log --------------------------------------------------------------------------


def test_the_log_filters_orders_and_pages(client, fleet):
    everything = client.get("/log", params={"order": "asc"}).json()
    assert everything["total"] == 11  # the provinces, and a create and a status of each note
    ids = [e["id"] for e in everything["items"]]
    assert ids == sorted(ids)
    assert [e["id"] for e in client.get("/log").json()["items"]] == sorted(ids, reverse=True)  # newest first

    def log(**params):
        return client.get("/log", params={"order": "asc", **params}).json()

    assert [e["action"] for e in log(note_number="R-10000002")["items"]] == ["create", "status"]
    assert log(tracking_id="AND-R-10000003")["total"] == 2  # its create and its status
    assert log(action="create")["total"] == 5
    only_503 = log(http_status=503)["items"]
    assert [(e["note_number"], e["action"], e["attempts"], e["error"]) for e in only_503] == [
        ("R-10000005", "status", 3, "service_unavailable")
    ]
    batch_id = everything["items"][0]["batch_id"]
    assert log(batch_id=batch_id)["total"] == 11 and log(batch_id="nope") == {"items": [], "total": 0}

    page = log(limit=4, offset=8)
    assert [e["id"] for e in page["items"]] == ids[8:] and page["total"] == 11


def test_a_log_entry_has_what_was_sent_and_what_came_back(client, fleet):
    create = client.get("/log", params={"note_number": "R-10000002", "action": "create"}).json()["items"][0]

    assert (create["operation"], create["http_status"], create["attempts"], create["error"]) == (
        "submit", 201, 1, None
    )
    assert create["request"]["service"] == "express" and create["request"]["recipient"]["city"] == "Rosario"
    assert create["response"] == {"tracking_id": "AND-R-10000002", "external_ref": "R-10000002"}
    assert create["tracking_id"] == "AND-R-10000002" and create["created_at"]
    provinces = client.get("/log", params={"action": "provinces"}).json()["items"][0]
    assert (provinces["note_number"], provinces["request"], "provinces" in provinces["response"]) == (
        None, None, True
    )


@pytest.mark.parametrize("params", [{"action": "delete"}, {"order": "sideways"}, {"limit": 501},
                                   {"http_status": "ok"}])
def test_a_wrong_log_parameter_is_a_422(client, params):
    assert client.get("/log", params=params).status_code == 422


# --- GET /operations -------------------------------------------------------------------


def test_the_operations_are_listed_newest_first_with_their_calls_by_http_status(client, fleet):
    first_batch = client.get("/log", params={"order": "asc"}).json()["items"][0]["batch_id"]
    resubmitted = client.post("/shipments", json=[raw_note(nro_remito="R-10000001")]).json()["batch_id"]
    refreshed = client.post("/shipments/refresh").json()["batch_id"]

    body = client.get("/operations").json()

    assert body["total"] == 3
    refresh, resubmit, submit = body["items"]
    assert [(o["batch_id"], o["operation"]) for o in (refresh, resubmit, submit)] == [
        (refreshed, "refresh"), (resubmitted, "submit"), (first_batch, "submit")
    ]
    assert (submit["calls"], submit["notes"]) == (11, 5)
    assert submit["by_http_status"] == {"200": 5, "201": 5, "503": 1}  # provinces and 4 statuses; the creates; E
    assert (resubmit["calls"], resubmit["notes"]) == (3, 1)
    assert resubmit["by_http_status"] == {"200": 2, "409": 1}  # provinces and status; the create
    assert (refresh["calls"], refresh["notes"]) == (5, 5)
    assert refresh["by_http_status"] == {"200": 4, "503": 1}
    assert submit["started_at"] <= submit["ended_at"] < refresh["started_at"]
    assert client.get("/operations", params={"limit": 1, "offset": 1}).json()["items"][0]["operation"] == "submit"


def test_a_call_that_got_no_answer_is_counted_as_no_response(client, store):
    call = Call(action="status", result=failure(None, "connection_error", attempts=3),
                note_number="R-10000001", tracking_id="AND1")

    store.record("b1", "refresh", [call, call])

    [operation] = client.get("/operations").json()["items"]
    assert operation["by_http_status"] == {"no_response": 2}
    assert (operation["calls"], operation["notes"]) == (2, 1)


def test_the_read_endpoints_of_an_empty_database(client):
    assert client.get("/operations").json() == {"items": [], "total": 0}
    assert client.get("/log").json() == {"items": [], "total": 0}
    assert client.get("/shipments").json() == {"items": [], "total": 0}

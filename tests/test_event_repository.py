import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.domain.dto import ExpresoShipmentStatus, FieldError
from app.domain.event import (
    ApiCallDetail,
    BatchFinishedDetail,
    EventType,
    IgnoredDetail,
    InvalidDetail,
    NewEvent,
)
from app.repositories.event_repository import EventRepository

CALL = ApiCallDetail(
    http_status=201,
    attempts=2,
    request={"external_ref": "R-1"},
    response={"tracking_id": "AND1", "external_ref": "R-1"},
)


def sent(number="R-1", tracking="AND1") -> NewEvent:
    return NewEvent(type=EventType.SENT, detail=CALL, note_number=number, tracking_id=tracking)


def finished(counts=None) -> NewEvent:
    return NewEvent(
        type=EventType.BATCH_FINISHED,
        detail=BatchFinishedDetail(operation="submit", counts=counts or {}),
    )


def test_stores_and_reads_back_every_field(events):
    events.add_many(
        "b1",
        [
            NewEvent(
                type=EventType.STATUS_CHECKED,
                detail=ApiCallDetail(http_status=200, attempts=1, response={"status": "DELIVERED"}),
                note_number="R-1",
                tracking_id="AND1",
                shipment_status=ExpresoShipmentStatus.DELIVERED,
            )
        ],
    )

    [event] = events.list_by_batch("b1")

    assert event.id == 1
    assert event.batch_id == "b1"
    assert event.type == EventType.STATUS_CHECKED
    assert event.note_number == "R-1"
    assert event.tracking_id == "AND1"
    assert event.shipment_status == ExpresoShipmentStatus.DELIVERED
    assert event.detail == {
        "http_status": 200, "attempts": 1, "request": None,
        "response": {"status": "DELIVERED"}, "error": None,
    }


def test_the_detail_keeps_the_request_and_the_response(events):
    events.add_many("b1", [sent()])
    detail = events.list_by_batch("b1")[0].detail
    assert detail["request"] == {"external_ref": "R-1"}
    assert detail["response"] == {"tracking_id": "AND1", "external_ref": "R-1"}
    assert (detail["http_status"], detail["attempts"]) == (201, 2)


def test_events_come_back_in_the_order_they_were_recorded(events):
    events.add_many("b1", [sent("R-1", "AND1"), sent("R-2", "AND2")])
    events.add_many("b1", [finished()])

    assert [(e.note_number, e.type) for e in events.list_by_batch("b1")] == [
        ("R-1", EventType.SENT),
        ("R-2", EventType.SENT),
        (None, EventType.BATCH_FINISHED),
    ]


def test_batches_do_not_mix(events):
    events.add_many("b1", [sent("R-1")])
    events.add_many("b2", [sent("R-2", "AND2")])

    assert [e.note_number for e in events.list_by_batch("b1")] == ["R-1"]
    assert [e.note_number for e in events.list_by_batch("b2")] == ["R-2"]


def test_the_timestamp_is_utc_and_comes_from_the_clock(tmp_path):
    local = timezone(timedelta(hours=-3))
    clock = lambda: datetime(2026, 9, 30, 10, 0, 0, tzinfo=local)
    repo = EventRepository(tmp_path / "t.db", clock=clock)

    repo.add_many("b1", [sent()])

    occurred_at = repo.list_by_batch("b1")[0].occurred_at
    assert occurred_at == datetime(2026, 9, 30, 13, 0, 0, tzinfo=UTC)
    assert occurred_at.utcoffset() == timedelta(0)


def test_all_the_events_of_a_call_share_one_timestamp(events):
    events.add_many("b1", [sent("R-1", "AND1"), sent("R-2", "AND2")])
    first, second = events.list_by_batch("b1")
    assert first.occurred_at == second.occurred_at


def test_add_many_is_all_or_nothing(events):
    class Boom(IgnoredDetail):
        def model_dump(self, **kwargs):
            raise RuntimeError("cannot serialize")

    good = NewEvent(type=EventType.IGNORED, detail=IgnoredDetail(carrier="x"), note_number="R-1")
    bad = NewEvent(type=EventType.IGNORED, detail=Boom(carrier="y"), note_number="R-2")

    with pytest.raises(RuntimeError):
        events.add_many("b1", [good, bad])

    assert events.list_by_batch("b1") == []


def test_counts_are_computed_from_the_events_and_skip_the_closing_one(events):
    events.add_many("b1", [sent("R-1", "AND1"), sent("R-2", "AND2")])
    events.add_many(
        "b1",
        [
            NewEvent(type=EventType.INVALID,
                     detail=InvalidDetail(errors=[FieldError(field="a", message="b")], raw={}),
                     note_number="R-3"),
            finished(),
        ],
    )

    assert events.counts("b1") == {"SENT": 2, "INVALID": 1}


def test_exists_and_is_finished(events):
    assert not events.exists("b1")
    events.add_many("b1", [sent()])
    assert events.exists("b1")
    assert not events.is_finished("b1")
    events.add_many("b1", [finished()])
    assert events.is_finished("b1")
    assert not events.is_finished("b2")


def test_there_are_indexes_for_the_columns_that_are_queried(events):
    with sqlite3.connect(events._db_path) as conn:
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(events)")}
    assert {"idx_events_batch", "idx_events_note", "idx_events_tracking"} <= indexes


def test_the_database_uses_wal(events):
    with sqlite3.connect(events._db_path) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_second_repository_on_the_same_file_sees_the_events(tmp_path):
    path = tmp_path / "t.db"
    EventRepository(path).add_many("b1", [sent()])
    assert len(EventRepository(path).list_by_batch("b1")) == 1


def test_an_old_events_table_is_reported_with_a_clear_message(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY, batch_id TEXT, "
            "occurred_at TEXT, note_number TEXT, type TEXT, detail TEXT)"
        )

    with pytest.raises(RuntimeError, match="Delete the database"):
        EventRepository(path)


def test_the_legacy_add_still_records_an_event(events):
    events.add("b1", EventType.STORED, "R-1", {"x": 1})
    [event] = events.list_by_batch("b1")
    assert (event.type, event.note_number, event.detail) == (EventType.STORED, "R-1", {"x": 1})

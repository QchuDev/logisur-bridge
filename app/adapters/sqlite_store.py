import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from app.config.rules import BATCHES_DEFAULT_LIMIT, EVENTS_DEFAULT_LIMIT
from app.domain.event import Event, EventType, NewEvent

EVENT_COLUMNS = (
    "id, batch_id, occurred_at, type, note_number, tracking_id, shipment_status, detail"
)
REQUIRED_COLUMNS = {
    "id", "batch_id", "occurred_at", "type", "note_number",
    "tracking_id", "shipment_status", "detail",
}
# The only columns `list_events` can filter by: they are written in the SQL, never taken from input.
FILTER_COLUMNS = ("type", "batch_id", "note_number", "tracking_id")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _to_event(row: tuple) -> Event:
    return Event(
        id=row[0],
        batch_id=row[1],
        occurred_at=datetime.fromisoformat(row[2]),
        type=row[3],
        note_number=row[4],
        tracking_id=row[5],
        shipment_status=row[6],
        detail=json.loads(row[7]),
    )


class EventRepository:
    """Append-only record of what happened. A batch is just the `batch_id` its events share."""

    def __init__(self, db_path: Path, clock: Callable[[], datetime] = _utc_now):
        self._db_path = db_path
        self._clock = clock
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            # WAL lets a reader (the UI) work while a submission is writing.
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id        TEXT NOT NULL,
                    occurred_at     TEXT NOT NULL,
                    type            TEXT NOT NULL,
                    note_number     TEXT,
                    tracking_id     TEXT,
                    shipment_status TEXT,
                    detail          TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
            if REQUIRED_COLUMNS - columns:
                raise RuntimeError(
                    f"The events table in {db_path} has an old structure "
                    f"(missing: {sorted(REQUIRED_COLUMNS - columns)}). "
                    "Delete the database file and run again."
                )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_batch ON events (batch_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_note ON events (note_number)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_tracking ON events (tracking_id)")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """One transaction: commits if the block ends well, rolls back if it raises."""
        conn = sqlite3.connect(self._db_path, timeout=5)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # --- writing -------------------------------------------------------------

    def add_many(self, batch_id: str, events: list[NewEvent]) -> None:
        """Records the events in one transaction: all of them or none."""
        now = self._clock().astimezone(UTC).isoformat(timespec="milliseconds")
        rows = [
            (
                batch_id,
                now,
                event.type,
                event.note_number,
                event.tracking_id,
                event.shipment_status,
                json.dumps(event.detail.model_dump(mode="json"), ensure_ascii=False),
            )
            for event in events
        ]
        with self._connection() as conn:
            conn.executemany(
                "INSERT INTO events "
                "(batch_id, occurred_at, type, note_number, tracking_id, shipment_status, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    # --- reading one batch -----------------------------------------------------

    def list_by_batch(self, batch_id: str) -> list[Event]:
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT {EVENT_COLUMNS} FROM events WHERE batch_id = ? ORDER BY id", (batch_id,)
            ).fetchall()
        return [_to_event(r) for r in rows]

    def counts(self, batch_id: str) -> dict[str, int]:
        """Events of the batch by type. The counts are computed, never stored."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT type, COUNT(*) FROM events WHERE batch_id = ? AND type != ? GROUP BY type",
                (batch_id, EventType.BATCH_FINISHED),
            ).fetchall()
        return dict(rows)

    def exists(self, batch_id: str) -> bool:
        with self._connection() as conn:
            return conn.execute(
                "SELECT 1 FROM events WHERE batch_id = ? LIMIT 1", (batch_id,)
            ).fetchone() is not None

    def is_finished(self, batch_id: str) -> bool:
        with self._connection() as conn:
            return conn.execute(
                "SELECT 1 FROM events WHERE batch_id = ? AND type = ? LIMIT 1",
                (batch_id, EventType.BATCH_FINISHED),
            ).fetchone() is not None

    # --- reading across batches (for the monitor) -------------------------------

    def list_events(
        self,
        *,
        type: str | None = None,
        batch_id: str | None = None,
        note_number: str | None = None,
        tracking_id: str | None = None,
        limit: int = EVENTS_DEFAULT_LIMIT,
        offset: int = 0,
    ) -> list[Event]:
        """Events matching every filter that is given, newest first."""
        values = {
            "type": type, "batch_id": batch_id,
            "note_number": note_number, "tracking_id": tracking_id,
        }
        clauses = [f"{column} = ?" for column in FILTER_COLUMNS if values[column] is not None]
        params = [values[column] for column in FILTER_COLUMNS if values[column] is not None]
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT {EVENT_COLUMNS} FROM events {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return [_to_event(r) for r in rows]

    def list_batches(self, limit: int = BATCHES_DEFAULT_LIMIT) -> list[dict]:
        """The latest batches: id, start, whether they finished, which operation, counts."""
        with self._connection() as conn:
            batches = conn.execute(
                "SELECT batch_id, MIN(occurred_at), SUM(type = ?) FROM events "
                "GROUP BY batch_id ORDER BY MAX(id) DESC LIMIT ?",
                (EventType.BATCH_FINISHED, limit),
            ).fetchall()
            ids = [b[0] for b in batches]
            marks = ",".join("?" * len(ids))
            counts = conn.execute(
                f"SELECT batch_id, type, COUNT(*) FROM events "
                f"WHERE batch_id IN ({marks}) AND type != ? GROUP BY batch_id, type",
                (*ids, EventType.BATCH_FINISHED),
            ).fetchall()
            closing = conn.execute(
                f"SELECT batch_id, detail FROM events WHERE batch_id IN ({marks}) AND type = ?",
                (*ids, EventType.BATCH_FINISHED),
            ).fetchall()
        by_batch: dict[str, dict[str, int]] = {i: {} for i in ids}
        for batch_id, type_, count in counts:
            by_batch[batch_id][type_] = count
        operation = {batch_id: json.loads(detail).get("operation") for batch_id, detail in closing}
        return [
            {
                "batch_id": batch_id,
                "started_at": datetime.fromisoformat(started),
                "finished": bool(finished),
                "operation": operation.get(batch_id),
                "counts": by_batch[batch_id],
            }
            for batch_id, started, finished in batches
        ]

    def current_states(self) -> list[Event]:
        """The latest STATUS_CHECKED event of every shipment, newest first."""
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT {EVENT_COLUMNS} FROM events WHERE type = ? AND id IN "
                "(SELECT MAX(id) FROM events WHERE type = ? GROUP BY tracking_id) ORDER BY id DESC",
                (EventType.STATUS_CHECKED, EventType.STATUS_CHECKED),
            ).fetchall()
        return [_to_event(r) for r in rows]

    def known_shipments(self) -> list[tuple[str, str | None]]:
        """(tracking_id, note_number) of every shipment Expreso is known to have."""
        with self._connection() as conn:
            return conn.execute(
                "SELECT tracking_id, MAX(note_number) FROM events WHERE type IN (?, ?) "
                "GROUP BY tracking_id ORDER BY MIN(id)",
                (EventType.SENT, EventType.ALREADY_EXISTED),
            ).fetchall()

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.domain.dto import ExpresoShipmentStatus
from app.domain.event import Event, EventType, NewEvent
from app.repositories.delivery_note_repository import DEFAULT_DB_PATH

REQUIRED_COLUMNS = {
    "id", "batch_id", "occurred_at", "type", "note_number",
    "tracking_id", "shipment_status", "detail",
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EventRepository:
    """Append-only record of what happened. A batch is just the `batch_id` its events share."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH, clock: Callable[[], datetime] = _utc_now):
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

    def add(
        self,
        batch_id: str,
        type: EventType,
        note_number: str | None = None,
        detail: dict[str, Any] | BaseModel | None = None,
        *,
        tracking_id: str | None = None,
        shipment_status: ExpresoShipmentStatus | None = None,
    ) -> None:
        """Records one event without checking its shape.

        Legacy: the notes flow that still uses it goes away with the stored notes;
        new code uses `add_many` with `NewEvent`.
        """
        if isinstance(detail, BaseModel):
            detail = detail.model_dump(mode="json")
        now = self._clock().astimezone(UTC).isoformat(timespec="milliseconds")
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO events "
                "(batch_id, occurred_at, type, note_number, tracking_id, shipment_status, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    batch_id, now, type, note_number, tracking_id, shipment_status,
                    json.dumps(detail or {}, ensure_ascii=False),
                ),
            )

    def list_by_batch(self, batch_id: str) -> list[Event]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT id, batch_id, occurred_at, type, note_number, tracking_id, "
                "shipment_status, detail FROM events WHERE batch_id = ? ORDER BY id",
                (batch_id,),
            ).fetchall()
        return [
            Event(
                id=r[0],
                batch_id=r[1],
                occurred_at=datetime.fromisoformat(r[2]),
                type=r[3],
                note_number=r[4],
                tracking_id=r[5],
                shipment_status=r[6],
                detail=json.loads(r[7]),
            )
            for r in rows
        ]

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

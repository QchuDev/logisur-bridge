import json
import sqlite3
from pathlib import Path
from typing import Any

from app.domain.event import Event, EventType
from app.repositories.delivery_note_repository import DEFAULT_DB_PATH


class EventRepository:
    """Append-only record of what happened. A batch is just the `batch_id` its events share."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id    TEXT NOT NULL,
                    occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    note_number TEXT,
                    type        TEXT NOT NULL,
                    detail      TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_batch ON events (batch_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_note ON events (note_number)")

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def add(
        self,
        batch_id: str,
        type: EventType,
        note_number: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events (batch_id, note_number, type, detail) VALUES (?, ?, ?, ?)",
                (batch_id, note_number, type, json.dumps(detail or {}, ensure_ascii=False)),
            )

    def list_by_batch(self, batch_id: str) -> list[Event]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, batch_id, occurred_at, note_number, type, detail "
                "FROM events WHERE batch_id = ? ORDER BY id",
                (batch_id,),
            ).fetchall()
        return [
            Event(
                id=r[0], batch_id=r[1], occurred_at=r[2], note_number=r[3],
                type=r[4], detail=json.loads(r[5]),
            )
            for r in rows
        ]

    def counts(self, batch_id: str) -> dict[str, int]:
        """Events of the batch by type. The counts are computed, never stored."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT type, COUNT(*) FROM events WHERE batch_id = ? AND type != ? GROUP BY type",
                (batch_id, EventType.BATCH_FINISHED),
            ).fetchall()
        return dict(rows)

    def exists(self, batch_id: str) -> bool:
        with self._connect() as conn:
            return conn.execute(
                "SELECT 1 FROM events WHERE batch_id = ? LIMIT 1", (batch_id,)
            ).fetchone() is not None

    def is_finished(self, batch_id: str) -> bool:
        with self._connect() as conn:
            return conn.execute(
                "SELECT 1 FROM events WHERE batch_id = ? AND type = ? LIMIT 1",
                (batch_id, EventType.BATCH_FINISHED),
            ).fetchone() is not None

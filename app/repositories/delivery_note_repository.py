import sqlite3
from pathlib import Path

from app.domain.delivery_note import DeliveryNote

DEFAULT_DB_PATH = Path("data/logisur.db")


class DeliveryNoteRepository:
    """Stores validated delivery notes in SQLite. `note_number` is the unique key."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS delivery_notes (
                    note_number TEXT PRIMARY KEY,
                    payload     TEXT NOT NULL,
                    status      TEXT NOT NULL DEFAULT 'PENDING',
                    tracking_id TEXT,
                    attempts    INTEGER NOT NULL DEFAULT 0,
                    last_error  TEXT,
                    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def add(self, note: DeliveryNote) -> bool:
        """Stores the note. Returns False if a note with that number already exists."""
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO delivery_notes (note_number, payload) VALUES (?, ?)",
                (note.note_number, note.model_dump_json()),
            )
            return cursor.rowcount == 1

    def count(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM delivery_notes").fetchone()[0]

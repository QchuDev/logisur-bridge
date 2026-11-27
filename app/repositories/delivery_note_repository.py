import sqlite3
from pathlib import Path

from app.domain.delivery_note import DeliveryNote, DispatchStatus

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

    def get_pending(self) -> list[DeliveryNote]:
        """Notes that still have to be sent to Expreso, in load order."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM delivery_notes WHERE status = ? ORDER BY created_at, rowid",
                (DispatchStatus.PENDING,),
            ).fetchall()
        return [DeliveryNote.model_validate_json(row[0]) for row in rows]

    def get_sent(self) -> list[tuple[str, str]]:
        """(note_number, tracking_id) of the notes Expreso already has, in load order."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT note_number, tracking_id FROM delivery_notes "
                "WHERE status = ? AND tracking_id IS NOT NULL ORDER BY created_at, rowid",
                (DispatchStatus.SENT,),
            ).fetchall()

    def mark_sent(self, note_number: str, tracking_id: str) -> None:
        self._update(note_number, DispatchStatus.SENT, tracking_id=tracking_id, last_error=None)

    def mark_rejected(self, note_number: str, error: str) -> None:
        self._update(note_number, DispatchStatus.REJECTED, last_error=error)

    def mark_failed(self, note_number: str, error: str) -> None:
        """Sending failed but can be retried: the note stays PENDING."""
        self._update(note_number, DispatchStatus.PENDING, last_error=error)

    def _update(self, note_number: str, status: DispatchStatus, **fields) -> None:
        columns = ", ".join(f"{name} = ?" for name in fields)
        columns = f", {columns}" if columns else ""
        with self._connect() as conn:
            conn.execute(
                f"UPDATE delivery_notes SET status = ?, attempts = attempts + 1, "
                f"updated_at = CURRENT_TIMESTAMP{columns} WHERE note_number = ?",
                (status, *fields.values(), note_number),
            )

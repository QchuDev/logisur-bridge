"""SQLite persistence: the log of every call to Expreso and the state of each shipment.

Two tables, written together in one transaction (`Store.record`):
- `api_log`: one row per call to Expreso, with what was sent and what came back, as JSON.
  It is only appended to.
- `shipments`: one row per shipment Expreso knows, with the data we sent and its latest status.
  The status is read from Expreso, so this table can be rebuilt from the log.

Notes that never reach Expreso (another carrier, invalid, repeated) are not stored.
"""
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from app.services.ports import CallResult

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE api_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id     TEXT NOT NULL,
    operation    TEXT NOT NULL,           -- 'submit' or 'refresh'
    created_at   TEXT NOT NULL,           -- UTC, ISO 8601
    note_number  TEXT,
    action       TEXT NOT NULL,           -- 'provinces', 'create' or 'status'
    http_status  INTEGER,                 -- NULL if there was no response
    attempts     INTEGER NOT NULL,
    tracking_id  TEXT,
    request      TEXT,                    -- JSON we sent
    response     TEXT,                    -- JSON Expreso answered
    error        TEXT                     -- our reading of what went wrong, if anything
);
CREATE INDEX idx_api_log_batch ON api_log (batch_id);
CREATE INDEX idx_api_log_note ON api_log (note_number);
CREATE INDEX idx_api_log_tracking ON api_log (tracking_id);

CREATE TABLE shipments (
    note_number       TEXT PRIMARY KEY,
    tracking_id       TEXT NOT NULL UNIQUE,
    recipient_name    TEXT NOT NULL,
    city              TEXT NOT NULL,
    province          TEXT NOT NULL,
    zip_code          TEXT NOT NULL,
    service           TEXT NOT NULL,      -- as Expreso names it: 'standard' or 'express'
    packages          INTEGER NOT NULL,
    weight_kg         REAL NOT NULL,
    declared_value    REAL NOT NULL,
    status            TEXT,               -- NULL until Expreso answers a status check
    estimated_delivery TEXT,
    checked_at        TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
"""

SHIPMENT_COLUMNS = (
    "note_number, tracking_id, recipient_name, city, province, zip_code, service, "
    "packages, weight_kg, declared_value, status, estimated_delivery, checked_at"
)
# What a shipment forgets when Expreso gives it another tracking_id: the status is the old one's.
RESET_STATUS = "status = NULL, estimated_delivery = NULL, checked_at = NULL"
INSERT_SHIPMENT = (
    "INSERT INTO shipments (note_number, tracking_id, recipient_name, city, province, zip_code, "
    "service, packages, weight_kg, declared_value, created_at, updated_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _json(value: dict | None) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


@dataclass(frozen=True)
class Call:
    """A call to Expreso to record: what was asked and what came back."""

    action: Literal["provinces", "create", "status"]
    result: CallResult
    note_number: str | None = None
    tracking_id: str | None = None  # of the shipment, for `create` (when it worked) and `status`
    request: dict | None = None  # the payload of a `create`


class Store:
    def __init__(self, db_path: Path, clock: Callable[[], datetime] = _utc_now):
        self._db_path = db_path
        self._clock = clock
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            # WAL lets a reader (the UI) work while a submission is writing.
            conn.execute("PRAGMA journal_mode=WAL")
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if not tables:
                conn.executescript(SCHEMA)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif version != SCHEMA_VERSION or not {"api_log", "shipments"} <= tables:
                raise RuntimeError(
                    f"The database {db_path} has an old structure (version {version}, "
                    f"tables {sorted(tables)}), and there are no migrations. "
                    "Delete the database file and run again."
                )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """One transaction: commits if the block ends well, rolls back if it raises."""
        conn = sqlite3.connect(self._db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # --- writing -------------------------------------------------------------

    def record(
        self, batch_id: str, operation: Literal["submit", "refresh"], calls: list[Call]
    ) -> None:
        """Writes the log of the calls and what they say about the shipments: all or nothing.

        - A created shipment (201) is inserted, or replaced if the note was there.
        - One that already existed (409) is inserted if it is not there. If it is, its data is
          kept (Expreso does not compare it) but a different tracking_id is taken from Expreso.
        - A status (200) updates the shipment with that tracking_id.
        - Anything else only goes to the log.
        """
        now = self._clock().astimezone(UTC).isoformat(timespec="milliseconds")
        with self._connection() as conn:
            for call in calls:
                result = call.result
                conn.execute(
                    "INSERT INTO api_log (batch_id, operation, created_at, note_number, action, "
                    "http_status, attempts, tracking_id, request, response, error) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        batch_id, operation, now, call.note_number, call.action,
                        result.http_status, result.attempts, call.tracking_id,
                        _json(call.request), _json(result.body), result.error,
                    ),
                )
                if result.error is None:
                    self._update_shipment(conn, call, now)

    @staticmethod
    def _update_shipment(conn: sqlite3.Connection, call: Call, now: str) -> None:
        status = call.result.http_status
        if call.action == "create" and status in (201, 409):
            request = call.request
            recipient = request["recipient"]
            values = (
                call.note_number, call.tracking_id, recipient["name"], recipient["city"],
                recipient["province"], recipient["zip_code"], request["service"],
                request["packages"], request["weight_kg"], request["declared_value"], now, now,
            )
            if status == 201:
                conn.execute(
                    INSERT_SHIPMENT + "ON CONFLICT (note_number) DO UPDATE SET "
                    "tracking_id = excluded.tracking_id, recipient_name = excluded.recipient_name, "
                    "city = excluded.city, province = excluded.province, zip_code = excluded.zip_code, "
                    "service = excluded.service, packages = excluded.packages, "
                    "weight_kg = excluded.weight_kg, declared_value = excluded.declared_value, "
                    f"{RESET_STATUS}, updated_at = excluded.updated_at",
                    values,
                )
            else:
                conn.execute(
                    INSERT_SHIPMENT + "ON CONFLICT (note_number) DO UPDATE SET "
                    f"tracking_id = excluded.tracking_id, {RESET_STATUS}, "
                    "updated_at = excluded.updated_at WHERE shipments.tracking_id != excluded.tracking_id",
                    values,
                )
        elif call.action == "status" and status == 200:
            body = call.result.body
            conn.execute(
                "UPDATE shipments SET status = ?, estimated_delivery = ?, checked_at = ?, "
                "updated_at = ? WHERE tracking_id = ?",
                (body["status"], body.get("estimated_delivery"), now, now, call.tracking_id),
            )

    # --- reading -------------------------------------------------------------

    def list_shipments(self, status: str | None = None) -> list[dict]:
        """The shipments, newest first, optionally only the ones in a status."""
        where, params = ("WHERE status = ?", (status,)) if status else ("", ())
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT {SHIPMENT_COLUMNS} FROM shipments {where} ORDER BY rowid DESC", params
            ).fetchall()
        return [dict(row) for row in rows]

    def shipments_to_refresh(self) -> list[tuple[str, str]]:
        """(tracking_id, note_number) of every shipment, oldest first."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT tracking_id, note_number FROM shipments ORDER BY rowid"
            ).fetchall()
        return [(row["tracking_id"], row["note_number"]) for row in rows]

    def log(self, *, batch_id: str | None = None, note_number: str | None = None) -> list[dict]:
        """The calls to Expreso, oldest first; `request` and `response` are already decoded."""
        filters = {"batch_id": batch_id, "note_number": note_number}
        clauses = [f"{column} = ?" for column, value in filters.items() if value is not None]
        params = [value for value in filters.values() if value is not None]
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connection() as conn:
            rows = conn.execute(f"SELECT * FROM api_log {where} ORDER BY id", params).fetchall()
        entries = []
        for row in rows:
            entry = dict(row)
            for column in ("request", "response"):
                entry[column] = json.loads(entry[column]) if entry[column] else None
            entries.append(entry)
        return entries

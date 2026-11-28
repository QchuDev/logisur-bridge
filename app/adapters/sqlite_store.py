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
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from app.config.rules import OPEN_STATUSES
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
        conn.create_function("fold", 1, _fold, deterministic=True)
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
    # Every list has its `count_` twin with the same filters, to know how many there are in all.

    def list_shipments(
        self,
        *,
        statuses: list[str] | None = None,
        provinces: list[str] | None = None,
        services: list[str] | None = None,
        q: str | None = None,
        late: bool | None = None,
        attention: bool | None = None,
        today: date | None = None,
        sort: str = "-created",
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict]:
        """The shipments that match every filter given, in the order `sort` says.

        `sort` is a key of `SHIPMENT_SORT`, with a leading `-` for descending. `today` is the
        day `late` is judged against; without it nothing is late. Each row has `late`.
        """
        late_sql, late_params = _late(today)
        where, params = _shipment_where(
            statuses, provinces, services, q, late, attention, today
        )
        sql = (
            f"SELECT {SHIPMENT_COLUMNS}, created_at, {late_sql} AS late "
            f"FROM shipments {where} ORDER BY {_order(sort)}"
        )
        params = [*late_params, *params]
        if limit is not None:
            sql, params = sql + " LIMIT ? OFFSET ?", [*params, limit, offset]
        with self._connection() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

    def count_shipments(
        self,
        *,
        statuses: list[str] | None = None,
        provinces: list[str] | None = None,
        services: list[str] | None = None,
        q: str | None = None,
        late: bool | None = None,
        attention: bool | None = None,
        today: date | None = None,
    ) -> int:
        where, params = _shipment_where(statuses, provinces, services, q, late, attention, today)
        with self._connection() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM shipments {where}", params).fetchone()[0]

    def shipment_summary(self, today: date) -> dict:
        """How many shipments there are by status, how many are late or need attention, and the
        values the province and service filters can take."""
        with self._connection() as conn:
            by_status = {
                row["status"]: row["n"]
                for row in conn.execute("SELECT status, COUNT(*) n FROM shipments GROUP BY status")
            }
            provinces = [r[0] for r in conn.execute("SELECT DISTINCT province FROM shipments ORDER BY 1")]
            services = [r[0] for r in conn.execute("SELECT DISTINCT service FROM shipments ORDER BY 1")]
        return {
            "total": sum(by_status.values()),
            "by_status": by_status,
            "late": self.count_shipments(late=True, today=today),
            "attention": self.count_shipments(attention=True, today=today),
            "provinces": provinces,
            "services": services,
        }

    def shipments_to_refresh(self) -> list[tuple[str, str]]:
        """(tracking_id, note_number) of every shipment, oldest first."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT tracking_id, note_number FROM shipments ORDER BY rowid"
            ).fetchall()
        return [(row["tracking_id"], row["note_number"]) for row in rows]

    def log(
        self,
        *,
        batch_id: str | None = None,
        note_number: str | None = None,
        tracking_id: str | None = None,
        http_status: int | None = None,
        action: str | None = None,
        newest_first: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict]:
        """The calls to Expreso that match every filter given; `request` and `response` are
        already decoded."""
        where, params = _log_where(batch_id, note_number, tracking_id, http_status, action)
        sql = f"SELECT * FROM api_log {where} ORDER BY id {'DESC' if newest_first else 'ASC'}"
        if limit is not None:
            sql, params = sql + " LIMIT ? OFFSET ?", [*params, limit, offset]
        with self._connection() as conn:
            return [_decode(row) for row in conn.execute(sql, params).fetchall()]

    def count_log(
        self,
        *,
        batch_id: str | None = None,
        note_number: str | None = None,
        tracking_id: str | None = None,
        http_status: int | None = None,
        action: str | None = None,
    ) -> int:
        where, params = _log_where(batch_id, note_number, tracking_id, http_status, action)
        with self._connection() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM api_log {where}", params).fetchone()[0]

    def list_operations(self, *, limit: int, offset: int = 0) -> list[dict]:
        """The latest operations (a batch of calls: a submission or a refresh), newest first.

        Each has when it started and ended, how many calls and notes it had, and its calls
        counted by HTTP status (`no_response` when there was none).
        """
        with self._connection() as conn:
            operations = [
                dict(row)
                for row in conn.execute(
                    "SELECT batch_id, operation, MIN(created_at) AS started_at, "
                    "MAX(created_at) AS ended_at, COUNT(*) AS calls, "
                    "COUNT(DISTINCT note_number) AS notes FROM api_log "
                    "GROUP BY batch_id, operation ORDER BY MAX(id) DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                )
            ]
            ids = [op["batch_id"] for op in operations]
            counts = conn.execute(
                "SELECT batch_id, http_status, COUNT(*) AS n FROM api_log "
                f"WHERE batch_id IN ({','.join('?' * len(ids))}) GROUP BY batch_id, http_status",
                ids,
            ).fetchall()
        by_status: dict[str, dict[str, int]] = {batch_id: {} for batch_id in ids}
        for row in counts:
            key = "no_response" if row["http_status"] is None else str(row["http_status"])
            by_status[row["batch_id"]][key] = row["n"]
        return [{**op, "by_http_status": by_status[op["batch_id"]]} for op in operations]

    def count_operations(self) -> int:
        with self._connection() as conn:
            return conn.execute("SELECT COUNT(DISTINCT batch_id) FROM api_log").fetchone()[0]

    def list_unsent(self, *, limit: int, offset: int = 0) -> list[dict]:
        """The last `create` of every note that has no shipment (Expreso refused it, or could
        not be reached), newest first. Notes that were created later are not here."""
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM api_log WHERE {UNSENT} ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [_decode(row) for row in rows]

    def count_unsent(self) -> int:
        with self._connection() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM api_log WHERE {UNSENT}").fetchone()[0]


# --- the queries -------------------------------------------------------------------------

# The columns a list of shipments can be sorted by (a key of the API -> a column).
SHIPMENT_SORT = {
    "created": "rowid",
    "note_number": "note_number",
    "recipient": "recipient_name",
    "city": "city",
    "province": "province",
    "status": "status",
    "estimated_delivery": "estimated_delivery",
}
# A note whose latest `create` is not a shipment: the note has no row in `shipments`.
UNSENT = (
    "action = 'create' AND note_number NOT IN (SELECT note_number FROM shipments) "
    "AND id = (SELECT MAX(id) FROM api_log AS later "
    "WHERE later.action = 'create' AND later.note_number = api_log.note_number)"
)


def _fold(text: str | None) -> str:
    """Lowercase and without accents, so that 'cordoba' finds 'Córdoba'."""
    decomposed = unicodedata.normalize("NFD", text or "")
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()


def _late(today: date | None) -> tuple[str, list]:
    """SQL that is 1 for a shipment that should have arrived and has not, and its parameters."""
    if today is None:
        return "0", []
    marks = ",".join("?" * len(OPEN_STATUSES))
    return (
        f"COALESCE(status IN ({marks}) AND estimated_delivery < ?, 0)",
        [*OPEN_STATUSES, today.isoformat()],
    )


def _shipment_where(statuses, provinces, services, q, late, attention, today) -> tuple[str, list]:
    clauses: list[str] = []
    params: list = []
    for column, values in (("status", statuses), ("province", provinces), ("service", services)):
        if values:
            clauses.append(f"{column} IN ({','.join('?' * len(values))})")
            params += list(values)
    if q and q.strip():
        fields = ("note_number", "tracking_id", "recipient_name", "city", "zip_code")
        clauses.append("(" + " OR ".join(f"instr(fold({f}), fold(?)) > 0" for f in fields) + ")")
        params += [q.strip()] * len(fields)
    late_sql, late_params = _late(today)
    if late is not None:
        clauses.append(late_sql if late else f"NOT {late_sql}")
        params += late_params
    if attention is not None:
        needs = f"(COALESCE(status = 'EXCEPTION', 0) OR {late_sql})"
        clauses.append(needs if attention else f"NOT {needs}")
        params += late_params
    return (f"WHERE {' AND '.join(clauses)}" if clauses else ""), params


def _order(sort: str) -> str:
    column = SHIPMENT_SORT.get(sort.lstrip("-"))
    if column is None:
        raise ValueError(f"cannot sort by {sort!r}: use one of {sorted(SHIPMENT_SORT)}")
    return f"{column} {'DESC' if sort.startswith('-') else 'ASC'}, rowid DESC"


def _log_where(batch_id, note_number, tracking_id, http_status, action) -> tuple[str, list]:
    filters = {
        "batch_id": batch_id, "note_number": note_number, "tracking_id": tracking_id,
        "http_status": http_status, "action": action,
    }
    given = {column: value for column, value in filters.items() if value is not None}
    clauses = [f"{column} = ?" for column in given]
    return (f"WHERE {' AND '.join(clauses)}" if clauses else ""), list(given.values())


def _decode(row: sqlite3.Row) -> dict:
    entry = dict(row)
    for column in ("request", "response"):
        entry[column] = json.loads(entry[column]) if entry[column] else None
    return entry

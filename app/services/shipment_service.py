import uuid
from collections.abc import Callable
from functools import cache
from typing import Any

from pydantic import ValidationError

from app.adapters.expreso.mapper import to_shipment_payload
from app.adapters.sqlite_store import EventRepository
from app.domain.carrier import is_same_carrier
from app.domain.delivery_note import DeliveryNote, field_path
from app.domain.event import (
    ApiCallDetail,
    BatchFinishedDetail,
    DuplicateDetail,
    EventType,
    FieldError,
    IgnoredDetail,
    InvalidDetail,
    NewEvent,
)
from app.domain.shipment_status import ExpresoShipmentStatus
from app.services.ports import CallResult, ShipmentGateway
from app.services.results import NoteResult, RefreshResult, SubmitResult

Provinces = Callable[[], CallResult]
Processed = tuple[list[NewEvent], list[FieldError]]  # a note's events, and what to fix in it


def _pick(raw: dict, *names: str) -> Any:
    """The value of the first of `names` the note has: the export key or the English name."""
    for name in names:
        if name in raw:
            return raw[name]
    return None


def _invalid(number: str | None, errors: list[FieldError], raw: dict) -> Processed:
    detail = InvalidDetail(errors=errors, raw=raw)
    return [NewEvent(type=EventType.INVALID, detail=detail, note_number=number)], errors


def _expreso_field_errors(body: dict) -> list[FieldError]:
    """The fields Expreso says are wrong (a 422), as errors of ours."""
    details = body.get("details")
    return [
        FieldError(field=d["field"], code="rejected_by_expreso", message=d["message"])
        for d in (details if isinstance(details, list) else [])
        if isinstance(d, dict) and isinstance(d.get("field"), str) and isinstance(d.get("message"), str)
    ]


def _rejection_reason(body: dict) -> str:
    """Why Expreso refused the data: its field errors, or its own `error` if it gave none."""
    fields = [f"{e.field}: {e.message}" for e in _expreso_field_errors(body)]
    return "; ".join(fields) or body["error"]


def _note_result(position: int, events: list[NewEvent], errors: list[FieldError]) -> NoteResult:
    """What happened to a note, read from the events it produced (the first one says it)."""
    first = events[0]
    detail = first.detail
    called = isinstance(detail, ApiCallDetail)
    return NoteResult(
        position=position,
        note_number=first.note_number,
        outcome=first.type.value.lower(),
        tracking_id=first.tracking_id,
        http_status=detail.http_status if called else None,
        errors=errors,
        reason=detail.error if called and not errors else None,
    )


class ShipmentService:
    """Takes delivery notes from an export and creates their shipments in Expreso.

    Nothing is stored but events: one per note for what happened to it, plus the
    answers of Expreso. Expreso is the one that knows which shipments exist: a
    note it already has comes back as a 409 with its tracking_id, so submitting
    the same export twice does not duplicate anything.
    """

    def __init__(self, gateway: ShipmentGateway, events: EventRepository):
        self._gateway = gateway
        self._events = events

    def submit(self, notes: list[Any]) -> SubmitResult:
        """Processes every note, records its events and closes the batch.

        `notes` are the items of the export as they came, not yet validated: a note that
        is broken is recorded as invalid and the rest go on. The events of each note are
        recorded together as soon as the note is done, so a batch that is cut short keeps
        what it did, and stays unfinished.
        """
        batch_id = uuid.uuid4().hex
        provinces = cache(self._gateway.get_provinces)  # read once per submission, failure included
        first_seen: dict[str, int] = {}
        results: list[NoteResult] = []

        for position, raw in enumerate(notes):
            events, errors = self._process(raw, position, first_seen, provinces)
            self._events.add_many(batch_id, events)
            results.append(_note_result(position, events, errors))

        counts = self._events.counts(batch_id)
        self._events.add_many(
            batch_id,
            [
                NewEvent(
                    type=EventType.BATCH_FINISHED,
                    detail=BatchFinishedDetail(operation="submit", counts=counts),
                )
            ],
        )
        return SubmitResult.from_counts(batch_id, counts, results)

    # --- one note ------------------------------------------------------------

    def refresh(self) -> RefreshResult:
        """Asks Expreso again for the status of every shipment it is known to have.

        Records a STATUS_CHECKED (or STATUS_CHECK_FAILED) event for each and closes the batch.
        """
        batch_id = uuid.uuid4().hex
        for tracking_id, note_number in self._events.known_shipments():
            self._events.add_many(batch_id, [self._check_status(note_number, tracking_id)])

        counts = self._events.counts(batch_id)
        self._events.add_many(
            batch_id,
            [
                NewEvent(
                    type=EventType.BATCH_FINISHED,
                    detail=BatchFinishedDetail(operation="refresh", counts=counts),
                )
            ],
        )
        return RefreshResult(
            batch_id=batch_id,
            checked=counts.get(EventType.STATUS_CHECKED, 0),
            failed=counts.get(EventType.STATUS_CHECK_FAILED, 0),
        )

    # --- one note ------------------------------------------------------------

    def _process(
        self,
        raw: Any,
        position: int,
        first_seen: dict[str, int],
        provinces: Provinces,
    ) -> Processed:
        if not isinstance(raw, dict):
            error = FieldError(field="", code="not_an_object", message="A note must be a JSON object")
            return _invalid(None, [error], {"value": raw})

        number = _pick(raw, "nro_remito", "note_number")
        number = number if isinstance(number, str) else None
        carrier = _pick(raw, "transportista", "carrier")
        if not isinstance(carrier, str):
            missing = carrier is None
            error = FieldError(
                field="carrier",
                code="missing" if missing else "string_type",
                message="Field required" if missing else "Input should be a valid string",
            )
            return _invalid(number, [error], raw)

        if not is_same_carrier(carrier):
            event = NewEvent(
                type=EventType.IGNORED, detail=IgnoredDetail(carrier=carrier), note_number=number
            )
            return [event], []

        try:
            note = DeliveryNote.model_validate(raw)
        except ValidationError as exc:
            errors = [
                FieldError(field=field_path(e["loc"]), code=e["type"], message=e["msg"])
                for e in exc.errors()
            ]
            return _invalid(number, errors, raw)

        if note.note_number in first_seen:
            event = NewEvent(
                type=EventType.DUPLICATE,
                detail=DuplicateDetail(first_position=first_seen[note.note_number]),
                note_number=note.note_number,
            )
            return [event], []
        first_seen[note.note_number] = position

        return self._create_shipment(note, provinces)

    def _create_shipment(self, note: DeliveryNote, provinces: Provinces) -> Processed:
        number = note.note_number

        read = provinces()
        if read.error is not None:
            detail = ApiCallDetail(
                http_status=read.http_status,
                attempts=read.attempts,
                response=read.body,
                error=f"provinces_unavailable: {read.error}",
            )
            return [NewEvent(type=EventType.FAILED, detail=detail, note_number=number)], []

        try:
            payload = to_shipment_payload(note, read.body["provinces"])
        except ValueError as exc:
            detail = ApiCallDetail(error=str(exc))  # no call was made
            error = FieldError(field="recipient.province", code="unknown_province", message=str(exc))
            return [NewEvent(type=EventType.REJECTED, detail=detail, note_number=number)], [error]

        created = self._gateway.create_shipment(payload)

        def call_detail(error: str | None = None) -> ApiCallDetail:
            return ApiCallDetail(
                http_status=created.http_status,
                attempts=created.attempts,
                request=payload,
                response=created.body,
                error=error,
            )

        if created.error is not None:
            event = NewEvent(type=EventType.FAILED, detail=call_detail(created.error), note_number=number)
            return [event], []
        if created.http_status == 422:
            event = NewEvent(
                type=EventType.REJECTED,
                detail=call_detail(_rejection_reason(created.body)),
                note_number=number,
            )
            return [event], _expreso_field_errors(created.body)

        type_ = EventType.SENT if created.http_status == 201 else EventType.ALREADY_EXISTED
        tracking_id = created.body["tracking_id"]
        events = [
            NewEvent(type=type_, detail=call_detail(), note_number=number, tracking_id=tracking_id),
            self._check_status(number, tracking_id),
        ]
        return events, []

    def _check_status(self, note_number: str, tracking_id: str) -> NewEvent:
        checked = self._gateway.get_shipment_status(tracking_id)
        detail = ApiCallDetail(
            http_status=checked.http_status,
            attempts=checked.attempts,
            response=checked.body,
            error=checked.error,
        )
        if checked.error is not None:
            return NewEvent(
                type=EventType.STATUS_CHECK_FAILED,
                detail=detail,
                note_number=note_number,
                tracking_id=tracking_id,
            )
        return NewEvent(
            type=EventType.STATUS_CHECKED,
            detail=detail,
            note_number=note_number,
            tracking_id=tracking_id,
            shipment_status=ExpresoShipmentStatus(checked.body["status"]),
        )

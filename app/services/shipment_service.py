import uuid
from functools import cache
from typing import Any

from pydantic import ValidationError

from app.adapters.sqlite_store import Call, Store
from app.domain.carrier import is_same_carrier
from app.domain.delivery_note import DeliveryNote, field_path
from app.domain.outcomes import FieldError, NoteOutcome
from app.services.ports import ShipmentGateway, UnknownProvince
from app.services.results import NoteResult, RefreshResult, SubmitResult

Processed = tuple[NoteResult, list[Call]]  # what happened to a note, and the calls to record


def _pick(raw: dict, *names: str) -> Any:
    """The value of the first of `names` the note has: the export key or the English name."""
    for name in names:
        if name in raw:
            return raw[name]
    return None


def _expreso_field_errors(body: dict) -> list[FieldError]:
    """The fields Expreso says are wrong (a 422), as errors of ours."""
    details = body.get("details")
    return [
        FieldError(field=d["field"], code="rejected_by_expreso", message=d["message"])
        for d in (details if isinstance(details, list) else [])
        if isinstance(d, dict)
        and isinstance(d.get("field"), str)
        and isinstance(d.get("message"), str)
    ]


class ShipmentService:
    """Takes delivery notes from an export and creates their shipments in Expreso.

    Each call to Expreso is logged, and the shipments Expreso knows are kept with their
    status (see `Store`). Notes that never reach Expreso are only reported in the result.
    Expreso is the one that knows which shipments exist: a note it already has comes back
    as a 409 with its tracking_id, so submitting the same export twice does not duplicate
    anything.
    """

    def __init__(self, gateway: ShipmentGateway, store: Store):
        self._gateway = gateway
        self._store = store

    def submit(self, notes: list[Any]) -> SubmitResult:
        """Processes every note and says what happened to each one.

        `notes` are the items of the export as they came, not yet validated: a note that
        is broken is reported as invalid and the rest go on. The calls of each note are
        recorded together as soon as the note is done, so a batch that is cut short keeps
        what it did.
        """
        batch_id = uuid.uuid4().hex

        @cache  # read once per submission, and only if there is a note to send
        def provinces():
            result = self._gateway.get_provinces()
            self._store.record(batch_id, "submit", [Call(action="provinces", result=result)])
            return result

        first_seen: dict[str, int] = {}
        results: list[NoteResult] = []
        for position, raw in enumerate(notes):
            result, calls = self._process(raw, position, first_seen, provinces)
            if calls:
                self._store.record(batch_id, "submit", calls)
            results.append(result)
        return SubmitResult.from_results(batch_id, results)

    def refresh(self) -> RefreshResult:
        """Asks Expreso again for the status of every shipment it is known to have."""
        batch_id = uuid.uuid4().hex
        checked = failed = 0
        for tracking_id, note_number in self._store.shipments_to_refresh():
            call = self._status_call(note_number, tracking_id)
            self._store.record(batch_id, "refresh", [call])
            if call.result.error is None:
                checked += 1
            else:
                failed += 1
        return RefreshResult(batch_id=batch_id, checked=checked, failed=failed)

    # --- one note ------------------------------------------------------------

    def _process(self, raw: Any, position: int, first_seen: dict[str, int], provinces) -> Processed:
        def result(number: str | None, outcome: NoteOutcome, **fields) -> NoteResult:
            return NoteResult(position=position, note_number=number, outcome=outcome, **fields)

        if not isinstance(raw, dict):
            error = FieldError(field="", code="not_an_object", message="A note must be a JSON object")
            return result(None, NoteOutcome.INVALID, errors=[error]), []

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
            return result(number, NoteOutcome.INVALID, errors=[error]), []

        if not is_same_carrier(carrier):
            return result(number, NoteOutcome.IGNORED), []

        try:
            note = DeliveryNote.model_validate(raw)
        except ValidationError as exc:
            errors = [
                FieldError(field=field_path(e["loc"]), code=e["type"], message=e["msg"])
                for e in exc.errors()
            ]
            return result(number, NoteOutcome.INVALID, errors=errors), []

        if note.note_number in first_seen:
            return result(note.note_number, NoteOutcome.DUPLICATE), []
        first_seen[note.note_number] = position

        return self._create_shipment(note, result, provinces)

    def _create_shipment(self, note: DeliveryNote, result, provinces) -> Processed:
        number = note.note_number

        read = provinces()
        if read.error is not None:
            reason = f"provinces_unavailable: {read.error}"
            return result(number, NoteOutcome.FAILED, http_status=read.http_status, reason=reason), []

        try:
            payload = self._gateway.build_payload(note, read.body["provinces"])
        except UnknownProvince as exc:
            error = FieldError(field="recipient.province", code="unknown_province", message=str(exc))
            return result(number, NoteOutcome.REJECTED, errors=[error]), []

        created = self._gateway.create_shipment(payload)
        worked = created.error is None and created.http_status in (201, 409)
        tracking_id = created.body["tracking_id"] if worked else None
        calls = [
            Call(
                action="create", result=created, note_number=number,
                tracking_id=tracking_id, request=payload,
            )
        ]

        if created.error is not None:
            outcome = result(
                number, NoteOutcome.FAILED, http_status=created.http_status, reason=created.error
            )
            return outcome, calls
        if created.http_status == 422:
            errors = _expreso_field_errors(created.body)
            outcome = result(
                number, NoteOutcome.REJECTED, http_status=422, errors=errors,
                reason=None if errors else created.body["error"],
            )
            return outcome, calls

        calls.append(self._status_call(number, tracking_id))
        sent = NoteOutcome.SENT if created.http_status == 201 else NoteOutcome.ALREADY_EXISTED
        outcome = result(number, sent, tracking_id=tracking_id, http_status=created.http_status)
        return outcome, calls

    def _status_call(self, note_number: str, tracking_id: str) -> Call:
        status = self._gateway.get_shipment_status(tracking_id)
        return Call(action="status", result=status, note_number=note_number, tracking_id=tracking_id)

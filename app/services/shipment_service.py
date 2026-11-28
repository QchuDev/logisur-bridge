import uuid

from pydantic import ValidationError

from app.adapters.expreso.mapper import to_shipment_payload
from app.domain.carrier import is_same_carrier
from app.domain.delivery_note import DeliveryNote, DeliveryNoteInput
from app.domain.dto import (
    ApiResult,
    DuplicateShipmentResponse,
    FieldError,
    ProvincesResponse,
    ShipmentCreatedResponse,
    ShipmentStatusResponse,
    ValidationErrorResponse,
)
from app.domain.event import (
    ApiCallDetail,
    BatchFinishedDetail,
    DuplicateDetail,
    EventType,
    IgnoredDetail,
    InvalidDetail,
    NewEvent,
)
from app.domain.results import RefreshResult, SubmitResult
from app.repositories.event_repository import EventRepository
from app.services.ports import ShipmentGateway


class _Provinces:
    """Reads the provinces of Expreso once per submission, and remembers the outcome."""

    def __init__(self, gateway: ShipmentGateway):
        self._gateway = gateway
        self._result: ApiResult | None = None

    def get(self) -> ApiResult:
        if self._result is None:
            self._result = self._gateway.get_provinces()
        return self._result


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

    def submit(self, inputs: list[DeliveryNoteInput]) -> SubmitResult:
        """Processes every note, records its events and closes the batch.

        The events of each note are recorded together as soon as the note is done,
        so a batch that is cut short keeps what it did, and stays unfinished.
        """
        batch_id = uuid.uuid4().hex
        provinces = _Provinces(self._gateway)
        first_seen: dict[str, int] = {}

        for position, item in enumerate(inputs):
            events = self._process(item, position, first_seen, provinces)
            self._events.add_many(batch_id, events)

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
        return SubmitResult.from_counts(batch_id, received=len(inputs), counts=counts)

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
        item: DeliveryNoteInput,
        position: int,
        first_seen: dict[str, int],
        provinces: _Provinces,
    ) -> list[NewEvent]:
        if not is_same_carrier(item.carrier):
            return [
                NewEvent(
                    type=EventType.IGNORED,
                    detail=IgnoredDetail(carrier=item.carrier),
                    note_number=item.note_number,
                )
            ]

        try:
            note = item.to_delivery_note()
        except ValidationError as exc:
            return [
                NewEvent(
                    type=EventType.INVALID,
                    detail=InvalidDetail(
                        errors=[
                            FieldError(field=".".join(str(p) for p in e["loc"]), message=e["msg"])
                            for e in exc.errors()
                        ],
                        raw=item.model_dump(mode="json", by_alias=True),
                    ),
                    note_number=item.note_number,
                )
            ]

        if note.note_number in first_seen:
            return [
                NewEvent(
                    type=EventType.DUPLICATE,
                    detail=DuplicateDetail(first_position=first_seen[note.note_number]),
                    note_number=note.note_number,
                )
            ]
        first_seen[note.note_number] = position

        return self._create_shipment(note, provinces)

    def _create_shipment(self, note: DeliveryNote, provinces: _Provinces) -> list[NewEvent]:
        number = note.note_number

        read = provinces.get()
        if not isinstance(read.body, ProvincesResponse):
            detail = ApiCallDetail(
                http_status=read.http_status,
                attempts=read.attempts,
                response=read.raw,
                error=f"provinces_unavailable: {read.body.error}",
            )
            return [NewEvent(type=EventType.FAILED, detail=detail, note_number=number)]

        try:
            payload = to_shipment_payload(note, read.body.provinces)
        except ValueError as exc:
            detail = ApiCallDetail(error=str(exc))  # no call was made
            return [NewEvent(type=EventType.REJECTED, detail=detail, note_number=number)]

        created = self._gateway.create_shipment(payload)
        body = created.body

        def call_detail(error: str | None = None) -> ApiCallDetail:
            return ApiCallDetail(
                http_status=created.http_status,
                attempts=created.attempts,
                request=payload,
                response=created.raw,
                error=error,
            )

        if isinstance(body, ShipmentCreatedResponse):
            type_, tracking_id = EventType.SENT, body.tracking_id
        elif isinstance(body, DuplicateShipmentResponse):
            type_, tracking_id = EventType.ALREADY_EXISTED, body.tracking_id
        elif isinstance(body, ValidationErrorResponse):
            reason = "; ".join(f"{d.field}: {d.message}" for d in body.details)
            return [
                NewEvent(
                    type=EventType.REJECTED,
                    detail=call_detail(reason or body.error),
                    note_number=number,
                )
            ]
        else:
            return [
                NewEvent(type=EventType.FAILED, detail=call_detail(body.error), note_number=number)
            ]

        return [
            NewEvent(type=type_, detail=call_detail(), note_number=number, tracking_id=tracking_id),
            self._check_status(number, tracking_id),
        ]

    def _check_status(self, note_number: str, tracking_id: str) -> NewEvent:
        checked = self._gateway.get_shipment_status(tracking_id)
        body = checked.body
        if isinstance(body, ShipmentStatusResponse):
            return NewEvent(
                type=EventType.STATUS_CHECKED,
                detail=ApiCallDetail(
                    http_status=checked.http_status, attempts=checked.attempts, response=checked.raw
                ),
                note_number=note_number,
                tracking_id=tracking_id,
                shipment_status=body.status,
            )
        return NewEvent(
            type=EventType.STATUS_CHECK_FAILED,
            detail=ApiCallDetail(
                http_status=checked.http_status,
                attempts=checked.attempts,
                response=checked.raw,
                error=body.error,
            ),
            note_number=note_number,
            tracking_id=tracking_id,
        )

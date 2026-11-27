from app.domain.delivery_note import DeliveryNoteInput, DispatchStatus
from app.domain.event import EventType
from app.services.delivery_note_service import DeliveryNoteService
from tests.helpers import make_input, make_note


def counts(result) -> dict:
    return result.model_dump(exclude={"batch_id"})


def test_stores_only_valid_expreso_andino_notes(repository, events):
    service = DeliveryNoteService(repository, events)
    result = service.load(
        [
            make_input(nro_remito="R-10000001"),  # valid
            make_input(nro_remito="R-10000002", transportista="Cruz del Norte"),  # other carrier
            make_input(nro_remito="R-10000003", bultos=0),  # invalid
            make_input(nro_remito="R-10000004", transportista="Exp. Andino"),  # valid, abbreviated
        ]
    )
    assert counts(result) == {
        "received": 4,
        "other_carrier": 1,
        "invalid": 1,
        "duplicates": 0,
        "stored": 2,
    }
    assert repository.count() == 2


def test_invalid_notes_of_other_carriers_count_as_other_carrier(repository, events):
    result = DeliveryNoteService(repository, events).load(
        [make_input(transportista="RETIRA CLIENTE", bultos=0)]
    )
    assert result.other_carrier == 1
    assert result.invalid == 0


def test_loading_the_same_notes_twice_does_not_duplicate(repository, events):
    service = DeliveryNoteService(repository, events)
    notes = [make_input(nro_remito="R-10000001"), make_input(nro_remito="R-10000002")]
    service.load(notes)
    second = service.load(notes)
    assert second.stored == 0
    assert second.duplicates == 2
    assert repository.count() == 2


def test_repeated_note_number_in_the_same_export_is_stored_once(repository, events):
    result = DeliveryNoteService(repository, events).load([make_input(), make_input()])
    assert (result.stored, result.duplicates) == (1, 1)


def test_an_existing_note_is_not_overwritten(repository, events):
    service = DeliveryNoteService(repository, events)
    service.load([make_input(bultos=2)])
    service.load([make_input(bultos=9)])
    assert repository.get_pending()[0].packages == 2


def test_sample_export_result(sample_export, repository, events):
    inputs = [DeliveryNoteInput.model_validate(raw) for raw in sample_export]
    result = DeliveryNoteService(repository, events).load(inputs)
    assert counts(result) == {
        "received": 51,
        "other_carrier": 27,
        "invalid": 3,
        "duplicates": 1,
        "stored": 20,
    }


def test_every_load_starts_a_new_batch(repository, events):
    service = DeliveryNoteService(repository, events)
    first = service.load([make_input()])
    second = service.load([make_input()])
    assert first.batch_id != second.batch_id


def test_records_one_event_per_note_with_its_result(repository, events):
    result = DeliveryNoteService(repository, events).load(
        [
            make_input(nro_remito="R-10000001"),
            make_input(nro_remito="R-10000002", transportista="Cruz del Norte"),
            make_input(nro_remito="R-10000003", bultos=0),
            make_input(nro_remito="R-10000001"),
        ]
    )

    recorded = [(e.note_number, e.type) for e in events.list_by_batch(result.batch_id)]

    assert recorded == [
        ("R-10000001", EventType.STORED),
        ("R-10000002", EventType.IGNORED),
        ("R-10000003", EventType.INVALID),
        ("R-10000001", EventType.DUPLICATE),
    ]


def test_ignored_event_keeps_the_original_carrier(repository, events):
    result = DeliveryNoteService(repository, events).load(
        [make_input(transportista="Cruz del Norte")]
    )
    assert events.list_by_batch(result.batch_id)[0].detail == {"carrier": "Cruz del Norte"}


def test_invalid_event_keeps_the_reason_and_the_raw_note(repository, events):
    result = DeliveryNoteService(repository, events).load(
        [make_input(nro_remito="R-10000003", destinatario={"codigo_postal": ""})]
    )

    event = events.list_by_batch(result.batch_id)[0]

    assert event.detail["errors"] == [
        {"field": "recipient.zip_code", "message": "String should have at least 1 character"}
    ]
    assert event.detail["raw"]["nro_remito"] == "R-10000003"
    assert event.detail["raw"]["destinatario"]["codigo_postal"] == ""


def test_batch_counts_come_from_the_events(sample_export, repository, events):
    inputs = [DeliveryNoteInput.model_validate(raw) for raw in sample_export]
    result = DeliveryNoteService(repository, events).load(inputs)

    assert events.counts(result.batch_id) == {
        "IGNORED": 27, "INVALID": 3, "DUPLICATE": 1, "STORED": 20,
    }


def test_new_notes_start_pending_without_tracking_id(repository, events):
    DeliveryNoteService(repository, events).load([make_input()])
    assert [n.note_number for n in repository.get_pending()] == ["R-10000001"]
    assert repository.add(make_note()) is False  # already there


def test_status_changes_are_recorded(repository):
    repository.add(make_note(nro_remito="R-10000001"))
    repository.add(make_note(nro_remito="R-10000002"))
    repository.add(make_note(nro_remito="R-10000003"))

    repository.mark_sent("R-10000001", "AND123")
    repository.mark_rejected("R-10000002", "packages: integer >= 1")
    repository.mark_failed("R-10000003", "service_unavailable")

    with repository._connect() as conn:
        rows = conn.execute(
            "SELECT note_number, status, tracking_id, attempts, last_error "
            "FROM delivery_notes ORDER BY note_number"
        ).fetchall()
    assert rows == [
        ("R-10000001", DispatchStatus.SENT, "AND123", 1, None),
        ("R-10000002", DispatchStatus.REJECTED, None, 1, "packages: integer >= 1"),
        ("R-10000003", DispatchStatus.PENDING, None, 1, "service_unavailable"),
    ]
    assert [n.note_number for n in repository.get_pending()] == ["R-10000003"]

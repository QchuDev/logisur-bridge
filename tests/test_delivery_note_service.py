from app.domain.delivery_note import DeliveryNoteInput, DispatchStatus
from app.services.delivery_note_service import DeliveryNoteService
from tests.helpers import make_input, make_note


def test_stores_only_valid_expreso_andino_notes(repository):
    service = DeliveryNoteService(repository)
    result = service.load(
        [
            make_input(nro_remito="R-10000001"),  # valid
            make_input(nro_remito="R-10000002", transportista="Cruz del Norte"),  # other carrier
            make_input(nro_remito="R-10000003", bultos=0),  # invalid
            make_input(nro_remito="R-10000004", transportista="Exp. Andino"),  # valid, abbreviated
        ]
    )
    assert result.model_dump() == {
        "received": 4,
        "other_carrier": 1,
        "invalid": 1,
        "duplicates": 0,
        "stored": 2,
    }
    assert repository.count() == 2


def test_invalid_notes_of_other_carriers_count_as_other_carrier(repository):
    result = DeliveryNoteService(repository).load(
        [make_input(transportista="RETIRA CLIENTE", bultos=0)]
    )
    assert result.other_carrier == 1
    assert result.invalid == 0


def test_loading_the_same_notes_twice_does_not_duplicate(repository):
    service = DeliveryNoteService(repository)
    notes = [make_input(nro_remito="R-10000001"), make_input(nro_remito="R-10000002")]
    service.load(notes)
    second = service.load(notes)
    assert second.stored == 0
    assert second.duplicates == 2
    assert repository.count() == 2


def test_repeated_note_number_in_the_same_export_is_stored_once(repository):
    result = DeliveryNoteService(repository).load([make_input(), make_input()])
    assert (result.stored, result.duplicates) == (1, 1)


def test_an_existing_note_is_not_overwritten(repository):
    service = DeliveryNoteService(repository)
    service.load([make_input(bultos=2)])
    service.load([make_input(bultos=9)])
    assert repository.get_pending()[0].packages == 2


def test_sample_export_result(sample_export, repository):
    inputs = [DeliveryNoteInput.model_validate(raw) for raw in sample_export]
    result = DeliveryNoteService(repository).load(inputs)
    assert result.model_dump() == {
        "received": 51,
        "other_carrier": 27,
        "invalid": 3,
        "duplicates": 1,
        "stored": 20,
    }


def test_new_notes_start_pending_without_tracking_id(repository):
    DeliveryNoteService(repository).load([make_input()])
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

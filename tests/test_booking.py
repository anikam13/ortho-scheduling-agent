from datetime import date, datetime

import pytest

from ortho_agent.booking import BookingService, Outcome
from ortho_agent.ehr import Appointment, FakeEHR, Patient, Status

MARIA = Patient("p1", "Maria", "Lopez", date(1971, 3, 14), "4155550101")
JAMES = Patient("p2", "James", "Chen", date(1988, 7, 2), "4155550102")


def slot(id, hour, status=Status.OPEN, patient=None):
    return Appointment(id, datetime(2026, 12, 7, hour), 15, "prov-03", "dept-1", "follow_up", status, patient)


@pytest.fixture
def ehr():
    return FakeEHR(
        patients=[MARIA, JAMES],
        slots=[slot("a1", 9, Status.BOOKED, "p1"), slot("s1", 10), slot("s2", 11), slot("s3", 12)],
    )


@pytest.fixture
def svc(ehr):
    return BookingService(ehr)


def open_slot(ehr, id):
    return ehr.appointments[id]


# Rule 1: confirm only after a read-back


def test_book_is_verified(ehr, svc):
    r = svc.book("p1", open_slot(ehr, "s1"))
    assert r.ok and not r.needs_staff
    assert ehr.appointments["s1"].status == Status.BOOKED and ehr.appointments["s1"].patient_id == "p1"
    assert ehr.calls[-1] == "get_appointment"  # the last thing it did was read back


def test_book_rejected_is_not_confirmed(ehr, svc):
    ehr.inject("book", "error")
    r = svc.book("p1", open_slot(ehr, "s1"))
    assert not r.ok and r.steps[0].outcome == Outcome.FAILED
    assert ehr.appointments["s1"].status == Status.OPEN


def test_slot_taken_by_someone_else(ehr, svc):
    s = open_slot(ehr, "s1")
    svc.book("p2", s)
    r = svc.book("p1", s)
    assert not r.ok and "another patient" in r.steps[0].detail


# Rule 2: after a timeout, read before retrying


def test_timeout_after_apply_is_not_double_booked(ehr, svc):
    ehr.inject("book", "timeout_after")
    r = svc.book("p1", open_slot(ehr, "s1"))
    assert r.ok
    assert ehr.calls.count("book") == 1  # saw it was applied, did not retry


def test_timeout_before_apply_retries_once(ehr, svc):
    ehr.inject("book", "timeout_before")
    r = svc.book("p1", open_slot(ehr, "s1"))
    assert r.ok
    assert ehr.calls.count("book") == 2


def test_error_response_but_saved_is_confirmed_not_rebooked(ehr, svc):
    # Seen live in athena Preview: HTTP 500 on a booking that was saved.
    ehr.inject("book", "error_after")
    r = svc.book("p1", open_slot(ehr, "s1"))
    assert r.ok and "despite an error" in r.steps[0].detail
    assert ehr.calls.count("book") == 1


def test_repeated_timeouts_give_up_without_confirming(ehr, svc):
    ehr.inject("book", "timeout_before")
    ehr.inject("book", "timeout_before")
    r = svc.book("p1", open_slot(ehr, "s1"))
    assert not r.ok and ehr.calls.count("book") == 2


def test_unreadable_outcome_is_unknown_and_goes_to_staff(ehr, svc):
    ehr.inject("book", "timeout_after")
    ehr.inject("get_appointment", "timeout")
    r = svc.book("p1", open_slot(ehr, "s1"))
    assert not r.ok and r.needs_staff and r.steps[0].outcome == Outcome.UNKNOWN


# Rule 3: keep the original until the new booking is verified


def test_reschedule_happy_path(ehr, svc):
    r = svc.reschedule("p1", "a1", open_slot(ehr, "s2"))
    assert r.ok and not r.needs_staff
    assert ehr.appointments["s2"].status == Status.BOOKED
    assert ehr.appointments["a1"].status == Status.CANCELLED


def test_reschedule_new_booking_fails_keeps_original(ehr, svc):
    ehr.inject("book", "error")
    r = svc.reschedule("p1", "a1", open_slot(ehr, "s2"))
    assert not r.ok
    assert ehr.appointments["a1"].status == Status.BOOKED  # original untouched
    assert "cancel" not in ehr.calls
    assert "keep original a1: succeeded" in r.handoff_note()


def test_reschedule_cancel_fails_flags_staff(ehr, svc):
    ehr.inject("cancel", "error")
    r = svc.reschedule("p1", "a1", open_slot(ehr, "s2"))
    assert r.ok and r.needs_staff  # new visit is real; original needs a person
    assert ehr.appointments["s2"].status == Status.BOOKED
    assert "staff must cancel original a1" in r.handoff_note()


def test_reschedule_refuses_someone_elses_appointment(ehr, svc):
    r = svc.reschedule("p2", "a1", open_slot(ehr, "s2"))
    assert not r.ok and r.needs_staff
    assert "book" not in ehr.calls


# Patients: never create a duplicate record


def test_existing_patient_is_matched_not_created(ehr, svc):
    p, step = svc.find_or_create_patient("maria", "lopez", date(1971, 3, 14))
    assert p.id == "p1" and "create_patient" not in ehr.calls


def test_create_timeout_after_apply_makes_no_duplicate(ehr, svc):
    ehr.inject("create_patient", "timeout_after")
    p, step = svc.find_or_create_patient("Ana", "Ruiz", date(1990, 5, 5))
    assert p is not None and step.outcome == Outcome.SUCCEEDED
    assert ehr.calls.count("create_patient") == 1
    assert len(ehr.search_patients("Ana", "Ruiz", date(1990, 5, 5))) == 1


def test_ambiguous_match_goes_to_front_desk(ehr, svc):
    ehr.create_patient("Maria", "Lopez", date(1971, 3, 14))
    p, step = svc.find_or_create_patient("Maria", "Lopez", date(1971, 3, 14))
    assert p is None and step.outcome == Outcome.FAILED and "front desk" in step.detail


# Cancel


def test_cancel_timeout_after_apply_verified(ehr, svc):
    ehr.inject("cancel", "timeout_after")
    r = svc.cancel("p1", "a1", "Patient request")
    assert r.ok and ehr.calls.count("cancel") == 1


def test_reset_restores_state(ehr, svc):
    svc.book("p1", open_slot(ehr, "s1"))
    ehr.reset()
    assert ehr.appointments["s1"].status == Status.OPEN and ehr.calls == []

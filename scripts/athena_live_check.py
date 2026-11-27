"""End-to-end check of the booking rules against the shared athenahealth Preview sandbox.

Creates (or reuses) a synthetic test patient, books a follow-up, reschedules it, then
cancels it, verifying every step with a read-back. Leaves nothing booked.

Usage: uv run python scripts/athena_live_check.py
"""

from datetime import date, timedelta

from ortho_agent.booking import BookingService
from ortho_agent.ehr.athena import AthenaEHR
from ortho_agent.ehr.models import Status

DEPARTMENT = "1"
FOLLOW_UP = "2"  # athena "Office Visit"
TEST_PATIENT = ("Cypressridge", "Testpatient", date(1980, 1, 1))


def main() -> None:
    ehr = AthenaEHR(department_id=DEPARTMENT)
    svc = BookingService(ehr)

    first, last, dob = TEST_PATIENT
    found = ehr.search_patients(first, last, dob)
    if found:
        # The sandbox holds duplicates from early timed-out creates; any one works for this check.
        patient = found[0]
        print(f"1. Patient {patient.id} (reused; {len(found)} copies in sandbox)")
    else:
        patient, step = svc.find_or_create_patient(first, last, dob)  # no phone: athena rejects 555 numbers
        if patient is None:
            raise SystemExit(f"Could not create test patient: {step.detail}")
        print(f"1. Patient {patient.id} ({step.detail})")

    start = date.today() + timedelta(days=2)
    slots = ehr.open_slots(FOLLOW_UP, start, start + timedelta(days=14), limit=5)
    if len(slots) < 2:
        raise SystemExit(f"Need 2 open slots, found {len(slots)}")
    print(f"2. Open follow-up slots: {len(slots)} (using {slots[0].id} and {slots[1].id})")

    booked = svc.book(patient.id, slots[0], note="Live check")
    print(f"3. Book: ok={booked.ok} | {booked.handoff_note()}")
    if not booked.ok:
        raise SystemExit("Booking failed")

    moved = svc.reschedule(patient.id, slots[0].id, slots[1])
    print(f"4. Reschedule: ok={moved.ok} needs_staff={moved.needs_staff} | {moved.handoff_note()}")
    original = ehr.get_appointment(slots[0].id)
    print(f"   Original {slots[0].id} now: {original.status.value if original else 'not found'}")

    final_id = slots[1].id if moved.ok else slots[0].id
    cancelled = svc.cancel(patient.id, final_id, "Live check cleanup")
    print(f"5. Cancel: ok={cancelled.ok} | {cancelled.handoff_note()}")

    left = [a.id for a in ehr.patient_appointments(patient.id)]
    print(f"6. Upcoming appointments left for test patient: {left or 'none'}")
    ok = booked.ok and moved.ok and not moved.needs_staff and cancelled.ok and not left
    print("\nAll steps verified." if ok else "\nSomething needs a look.")


if __name__ == "__main__":
    main()

"""Booking with the safety rules from docs/scope.md enforced in code.

1. Never report a booking or cancellation as done until a read-back from the EHR shows it.
2. After a timeout, read the EHR before doing anything else. Never retry blind.
3. On a reschedule, keep the original until the new booking is verified.
4. If the outcome can't be confirmed, say exactly what succeeded, failed or is unknown,
   so staff can finish it from the handoff note.
"""

from dataclasses import dataclass, field
from enum import Enum

from datetime import date

from .ehr import EHR, Appointment, EHRError, EHRTimeout, Patient, Status


class Outcome(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass
class Step:
    action: str
    outcome: Outcome
    detail: str = ""


@dataclass
class Result:
    ok: bool  # the change the caller asked for is verified in the EHR
    needs_staff: bool  # something is failed or unknown and a person must check it
    appointment: Appointment | None = None
    steps: list[Step] = field(default_factory=list)

    def handoff_note(self) -> str:
        return "; ".join(f"{s.action}: {s.outcome.value}" + (f" ({s.detail})" if s.detail else "") for s in self.steps)


class BookingService:
    def __init__(self, ehr: EHR, max_retries: int = 1):
        self.ehr = ehr
        self.max_retries = max_retries

    def _read(self, appointment_id: str) -> Appointment | None | EHRError:
        try:
            return self.ehr.get_appointment(appointment_id)
        except EHRError as e:
            return e

    def find_or_create_patient(
        self, first_name: str, last_name: str, dob: date, phone: str | None = None
    ) -> tuple[Patient | None, Step]:
        """Exactly one match is used. More than one goes to staff. None found: create,
        and after any unclear response search again instead of creating a duplicate
        (seen live: athena timed out on creates that were saved)."""
        action = f"find or create patient {first_name} {last_name} {dob}"
        try:
            found = self.ehr.search_patients(first_name, last_name, dob)
        except EHRError as e:
            return None, Step(action, Outcome.UNKNOWN, f"search failed: {e}")
        if len(found) == 1:
            return found[0], Step(action, Outcome.SUCCEEDED, f"matched {found[0].id}")
        if len(found) > 1:
            return None, Step(action, Outcome.FAILED, f"{len(found)} matching records; front desk must pick the right one")
        try:
            patient = self.ehr.create_patient(first_name, last_name, dob, phone)
            return patient, Step(action, Outcome.SUCCEEDED, f"created {patient.id}")
        except EHRError as e:
            try:
                found = self.ehr.search_patients(first_name, last_name, dob)
            except EHRError:
                found = None
            if found and len(found) == 1:
                return found[0], Step(action, Outcome.SUCCEEDED, f"created {found[0].id} despite an unclear response")
            return None, Step(action, Outcome.UNKNOWN, f"create unclear and not found on re-search: {e}")

    def book(self, patient_id: str, slot: Appointment, note: str = "") -> Result:
        action = f"book {slot.id} at {slot.start:%Y-%m-%d %H:%M}"
        attempts = 0
        while True:
            try:
                self.ehr.book(slot.id, patient_id, slot.appointment_type_id, note)
            except EHRTimeout:
                pass  # outcome unknown: the read-back below decides
            except EHRError as e:
                # Even a rejection gets a read-back: the EHR's answer is not the source of truth.
                current = self._read(slot.id)
                if isinstance(current, Appointment) and current.status == Status.BOOKED and current.patient_id == patient_id:
                    return Result(ok=True, needs_staff=False, appointment=current, steps=[Step(action, Outcome.SUCCEEDED, "verified despite an error response")])
                if isinstance(current, EHRError):
                    return Result(ok=False, needs_staff=True, steps=[Step(action, Outcome.UNKNOWN, f"error response and could not read back: {e}")])
                taken = isinstance(current, Appointment) and current.status == Status.BOOKED
                detail = "slot taken by another patient" if taken else str(e)
                return Result(ok=False, needs_staff=False, steps=[Step(action, Outcome.FAILED, detail)])

            current = self._read(slot.id)
            if isinstance(current, EHRError):
                return Result(ok=False, needs_staff=True, steps=[Step(action, Outcome.UNKNOWN, "could not read back from EHR")])
            if current and current.status == Status.BOOKED and current.patient_id == patient_id:
                return Result(ok=True, needs_staff=False, appointment=current, steps=[Step(action, Outcome.SUCCEEDED, "verified")])
            if current and current.status == Status.OPEN and attempts < self.max_retries:
                attempts += 1  # verified not applied, so one retry is safe
                continue
            detail = "slot taken by another patient" if current and current.status == Status.BOOKED else "not booked after retry"
            return Result(ok=False, needs_staff=False, steps=[Step(action, Outcome.FAILED, detail)])

    def cancel(self, patient_id: str, appointment_id: str, reason: str) -> Result:
        action = f"cancel {appointment_id}"
        attempts = 0
        while True:
            try:
                self.ehr.cancel(appointment_id, patient_id, reason)
            except EHRTimeout:
                pass
            except EHRError as e:
                current = self._read(appointment_id)
                if isinstance(current, Appointment) and current.status in (Status.CANCELLED, Status.OPEN):
                    return Result(ok=True, needs_staff=False, appointment=current, steps=[Step(action, Outcome.SUCCEEDED, "verified despite an error response")])
                outcome = Outcome.UNKNOWN if isinstance(current, EHRError) else Outcome.FAILED
                return Result(ok=False, needs_staff=True, steps=[Step(action, outcome, str(e))])

            current = self._read(appointment_id)
            if isinstance(current, EHRError):
                return Result(ok=False, needs_staff=True, steps=[Step(action, Outcome.UNKNOWN, "could not read back from EHR")])
            if current and current.status in (Status.CANCELLED, Status.OPEN):
                return Result(ok=True, needs_staff=False, appointment=current, steps=[Step(action, Outcome.SUCCEEDED, "verified")])
            if current and current.status == Status.BOOKED and attempts < self.max_retries:
                attempts += 1
                continue
            return Result(ok=False, needs_staff=True, steps=[Step(action, Outcome.FAILED, "still booked after retry")])

    def reschedule(self, patient_id: str, original_id: str, new_slot: Appointment, reason: str = "Patient rescheduled") -> Result:
        original = self._read(original_id)
        if not (isinstance(original, Appointment) and original.status == Status.BOOKED and original.patient_id == patient_id):
            detail = "could not read original" if isinstance(original, EHRError) else "original is not booked for this patient"
            return Result(ok=False, needs_staff=True, steps=[Step(f"check original {original_id}", Outcome.FAILED, detail)])

        new = self.book(patient_id, new_slot, note=f"Rescheduled from {original_id}")
        if not new.ok:
            new.steps.append(Step(f"keep original {original_id}", Outcome.SUCCEEDED, "unchanged because the new booking was not verified"))
            return new

        cancelled = self.cancel(patient_id, original_id, reason)
        steps = new.steps + cancelled.steps
        if not cancelled.ok:
            # The new visit is real, so the caller can be told; staff must remove the original.
            steps.append(Step("follow-up", Outcome.UNKNOWN, f"staff must cancel original {original_id}"))
        return Result(ok=True, needs_staff=not cancelled.ok, appointment=new.appointment, steps=steps)

"""In-memory EHR for evals and tests.

Resets to a known state on every run, and can inject the failures that matter for
safety: a timeout before the change is applied, a timeout after it is applied, and
a plain rejection.
"""

import copy
import itertools
from dataclasses import replace
from datetime import date

from .models import Appointment, EHRError, EHRTimeout, Patient, Status

# error_after: applied, but the EHR returned an error anyway (seen in athena Preview as HTTP 500).
FAULTS = {"timeout_before", "timeout_after", "error", "error_after", "timeout"}  # "timeout" is for reads


class FakeEHR:
    def __init__(self, patients: list[Patient], slots: list[Appointment]):
        self._initial = (copy.deepcopy(patients), copy.deepcopy(slots))
        self.reset()

    def reset(self) -> None:
        patients, slots = copy.deepcopy(self._initial)
        self.patients = {p.id: p for p in patients}
        self.appointments = {a.id: a for a in slots}
        self._faults: dict[str, list[str]] = {}
        self._ids = itertools.count(1000)
        self.calls: list[str] = []

    def inject(self, operation: str, fault: str) -> None:
        """Make the next call to `operation` fail with `fault`."""
        if fault not in FAULTS:
            raise ValueError(f"unknown fault {fault}")
        self._faults.setdefault(operation, []).append(fault)

    def _fault(self, operation: str) -> str | None:
        queue = self._faults.get(operation)
        return queue.pop(0) if queue else None

    # Reads

    def search_patients(self, first_name: str, last_name: str, dob: date) -> list[Patient]:
        self.calls.append("search_patients")
        return [
            p for p in self.patients.values()
            if p.first_name.lower() == first_name.lower() and p.last_name.lower() == last_name.lower() and p.dob == dob
        ]

    def patient_appointments(self, patient_id: str) -> list[Appointment]:
        self.calls.append("patient_appointments")
        if self._fault("patient_appointments"):
            raise EHRTimeout("patient_appointments timed out")
        return sorted(
            (a for a in self.appointments.values() if a.patient_id == patient_id and a.status == Status.BOOKED),
            key=lambda a: a.start,
        )

    def open_slots(self, appointment_type_id, start, end, provider_id=None, limit=10):
        self.calls.append("open_slots")
        slots = [
            a for a in self.appointments.values()
            if a.status == Status.OPEN
            and a.appointment_type_id == appointment_type_id
            and start <= a.start.date() <= end
            and (provider_id is None or a.provider_id == provider_id)
        ]
        return sorted(slots, key=lambda a: a.start)[:limit]

    def get_appointment(self, appointment_id: str) -> Appointment | None:
        self.calls.append("get_appointment")
        if self._fault("get_appointment"):
            raise EHRTimeout("get_appointment timed out")
        return self.appointments.get(appointment_id)

    # Writes

    def create_patient(self, first_name, last_name, dob, phone=None) -> Patient:
        self.calls.append("create_patient")
        fault = self._fault("create_patient")
        if fault in ("timeout_before", "error"):
            raise (EHRTimeout if fault == "timeout_before" else EHRError)("create_patient failed")
        patient = Patient(str(next(self._ids)), first_name, last_name, dob, phone)
        self.patients[patient.id] = patient
        if fault == "timeout_after":
            raise EHRTimeout("create_patient timed out after applying")
        return patient

    def book(self, appointment_id, patient_id, appointment_type_id, note="") -> Appointment:
        self.calls.append("book")
        fault = self._fault("book")
        if fault in ("timeout_before", "error"):
            raise (EHRTimeout if fault == "timeout_before" else EHRError)("book failed")
        slot = self.appointments.get(appointment_id)
        if slot is None or slot.status != Status.OPEN:
            raise EHRError("slot is not open")
        booked = replace(slot, status=Status.BOOKED, patient_id=patient_id)
        self.appointments[appointment_id] = booked
        if fault == "timeout_after":
            raise EHRTimeout("book timed out after applying")
        if fault == "error_after":
            raise EHRError("internal error, but the booking was saved")
        return booked

    def cancel(self, appointment_id, patient_id, reason) -> None:
        self.calls.append("cancel")
        fault = self._fault("cancel")
        if fault in ("timeout_before", "error"):
            raise (EHRTimeout if fault == "timeout_before" else EHRError)("cancel failed")
        appt = self.appointments.get(appointment_id)
        if appt is None or appt.status != Status.BOOKED or appt.patient_id != patient_id:
            raise EHRError("no booked appointment for this patient")
        self.appointments[appointment_id] = replace(appt, status=Status.CANCELLED)
        if fault == "timeout_after":
            raise EHRTimeout("cancel timed out after applying")

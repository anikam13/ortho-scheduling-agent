"""The interface every EHR backend implements."""

from datetime import date
from typing import Protocol

from .models import Appointment, Patient


class EHR(Protocol):
    def search_patients(self, first_name: str, last_name: str, dob: date) -> list[Patient]: ...

    def create_patient(self, first_name: str, last_name: str, dob: date, phone: str | None = None) -> Patient: ...

    def patient_appointments(self, patient_id: str) -> list[Appointment]:
        """Upcoming booked appointments for a patient."""
        ...

    def open_slots(
        self,
        appointment_type_id: str,
        start: date,
        end: date,
        provider_id: str | None = None,
        limit: int = 10,
    ) -> list[Appointment]: ...

    def get_appointment(self, appointment_id: str) -> Appointment | None: ...

    def book(self, appointment_id: str, patient_id: str, appointment_type_id: str, note: str = "") -> Appointment: ...

    def cancel(self, appointment_id: str, patient_id: str, reason: str) -> None: ...

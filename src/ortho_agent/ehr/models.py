"""Backend-neutral scheduling records.

An appointment and the open slot it was booked from share one id, matching
athenahealth's model: booking fills a slot rather than creating a new record.
"""

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum


class Status(str, Enum):
    OPEN = "open"
    BOOKED = "booked"
    CANCELLED = "cancelled"
    OTHER = "other"  # checked in, checked out, etc.


@dataclass(frozen=True)
class Patient:
    id: str
    first_name: str
    last_name: str
    dob: date
    phone: str | None = None


@dataclass(frozen=True)
class Appointment:
    id: str
    start: datetime
    duration_min: int
    provider_id: str
    department_id: str
    appointment_type_id: str
    status: Status
    patient_id: str | None = None


class EHRError(Exception):
    """The EHR rejected the request (4xx). It should not have changed anything, but callers still read back."""


class EHRTimeout(EHRError):
    """No clear answer: a timeout, a dropped connection or a server error (5xx).
    The change may or may not have been applied. athena's Preview sandbox has
    returned HTTP 500 on a booking that was in fact saved."""

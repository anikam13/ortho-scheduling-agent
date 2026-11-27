"""athenahealth athenaOne (MDP) backend for the Preview sandbox.

Booking fills an open slot, so the booked appointment keeps the slot's appointmentid.
Status codes: o = open, f = future (booked), x = cancelled, 2/3/4 = checked in/out/charged.
"""

import os
import time
from datetime import date, datetime
from pathlib import Path

import httpx

from .models import Appointment, EHRError, EHRTimeout, Patient, Status

STATUS = {"o": Status.OPEN, "f": Status.BOOKED, "x": Status.CANCELLED}


def load_env(path: Path | None = None) -> None:
    path = path or Path(__file__).resolve().parents[3] / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip() and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def _date(d: date) -> str:
    return d.strftime("%m/%d/%Y")


class AthenaEHR:
    def __init__(self, department_id: str, timeout: float | None = None):
        load_env()
        timeout = timeout or float(os.environ.get("ATHENA_TIMEOUT", "30"))
        self.base = os.environ.get("ATHENA_BASE_URL", "https://api.preview.platform.athenahealth.com")
        self.practice = os.environ.get("ATHENA_PRACTICE_ID", "195900")
        self.department_id = department_id
        self._client = httpx.Client(timeout=timeout)
        self._token: str | None = None
        self._token_expires = 0.0

    # HTTP

    def _auth(self) -> dict:
        if not self._token or time.time() > self._token_expires - 60:
            r = self._client.post(
                f"{self.base}/oauth2/v1/token",
                auth=(os.environ["ATHENA_CLIENT_ID"], os.environ["ATHENA_CLIENT_SECRET"]),
                data={"grant_type": "client_credentials", "scope": "athena/service/Athenanet.MDP.*"},
            )
            r.raise_for_status()
            body = r.json()
            self._token, self._token_expires = body["access_token"], time.time() + int(body.get("expires_in", 3600))
        return {"Authorization": f"Bearer {self._token}"}

    def _call(self, method: str, path: str, **kwargs):
        try:
            r = self._client.request(method, f"{self.base}/v1/{self.practice}{path}", headers=self._auth(), **kwargs)
        except httpx.TimeoutException as e:
            raise EHRTimeout(f"{method} {path} timed out") from e
        except httpx.HTTPError as e:
            raise EHRTimeout(f"{method} {path} failed in transit: {e}") from e
        if r.status_code >= 500:
            # Seen in Preview: HTTP 500 on a booking that was saved. Treat as unknown, not failed.
            raise EHRTimeout(f"{method} {path}: HTTP {r.status_code} {r.text[:300]}")
        if r.status_code >= 400:
            raise EHRError(f"{method} {path}: HTTP {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    # Mapping

    def _appointment(self, a: dict) -> Appointment:
        start = datetime.strptime(f"{a['date']} {a['starttime']}", "%m/%d/%Y %H:%M")
        return Appointment(
            id=str(a["appointmentid"]),
            start=start,
            duration_min=int(a.get("duration") or 0),
            provider_id=str(a.get("providerid", "")),
            department_id=str(a.get("departmentid", "")),
            appointment_type_id=str(a.get("appointmenttypeid", "")),
            status=STATUS.get(str(a.get("appointmentstatus", "")), Status.OTHER),
            patient_id=str(a["patientid"]) if a.get("patientid") else None,
        )

    @staticmethod
    def _patient(p: dict) -> Patient:
        return Patient(
            id=str(p["patientid"]),
            first_name=p.get("firstname", ""),
            last_name=p.get("lastname", ""),
            dob=datetime.strptime(p["dob"], "%m/%d/%Y").date(),
            phone=p.get("mobilephone") or p.get("homephone"),
        )

    # Interface

    def search_patients(self, first_name, last_name, dob):
        body = self._call("GET", "/patients", params={"firstname": first_name, "lastname": last_name, "dob": _date(dob)})
        return [self._patient(p) for p in (body or {}).get("patients", [])]

    def create_patient(self, first_name, last_name, dob, phone=None):
        # athena needs one contact field (phone, email, zip...) and ignores invalid phones such as 555 numbers.
        data = {"firstname": first_name, "lastname": last_name, "dob": _date(dob), "departmentid": self.department_id, "zip": "94110"}
        if phone:
            data["mobilephone"] = phone
        body = self._call("POST", "/patients", data=data)
        return Patient(str(body[0]["patientid"]), first_name, last_name, dob, phone)

    def patient_appointments(self, patient_id):
        body = self._call("GET", f"/patients/{patient_id}/appointments", params={"showcancelled": "false"})
        appts = [self._appointment(a) for a in (body or {}).get("appointments", [])]
        return sorted((a for a in appts if a.status == Status.BOOKED), key=lambda a: a.start)

    def open_slots(self, appointment_type_id, start, end, provider_id=None, limit=10):
        params = {
            "departmentid": self.department_id,
            "appointmenttypeid": appointment_type_id,
            "startdate": _date(start),
            "enddate": _date(end),
            "limit": limit,
            "ignoreschedulablepermission": "true",
        }
        if provider_id:
            params["providerid"] = provider_id
        body = self._call("GET", "/appointments/open", params=params)
        return [self._appointment(a) for a in (body or {}).get("appointments", [])]

    def get_appointment(self, appointment_id):
        try:
            body = self._call("GET", f"/appointments/{appointment_id}")
        except EHRError as e:
            if "HTTP 404" in str(e):
                return None
            raise
        rows = body if isinstance(body, list) else [body]
        return self._appointment(rows[0]) if rows and rows[0] else None

    def book(self, appointment_id, patient_id, appointment_type_id, note=""):
        # ignoreschedulablepermission is required (409 without it); departmentid is not sent (500 with it).
        data = {"patientid": patient_id, "appointmenttypeid": appointment_type_id, "ignoreschedulablepermission": "true"}
        if note:
            data["bookingnote"] = note
        body = self._call("PUT", f"/appointments/{appointment_id}", data=data)
        rows = body if isinstance(body, list) else [body]
        return self._appointment(rows[0])

    def cancel(self, appointment_id, patient_id, reason):
        self._call("PUT", f"/appointments/{appointment_id}/cancel", data={"patientid": patient_id, "cancellationreason": reason})

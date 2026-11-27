"""The agent's tools for one call, with the scope rules enforced here rather than in the prompt.

Enforced in code (see docs/scope.md):
- Nothing about a patient is read or changed until identity is verified (name, date of birth, phone).
  After two failed attempts every tool except transfer_call is refused.
- Booking needs a symptom screen with no warning signs. A warning sign stops scheduling for the
  rest of the call and the call can only end with a transfer.
- Only slots this call actually offered can be booked (no made-up slot ids).
- Writes go through BookingService, so nothing is reported booked or cancelled without a read-back.
- A call with an unresolved or unknown outcome can't end as "contained": it must be transferred.
"""

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .booking import BookingService, Result
from .ehr import EHR, Appointment, EHRError, Patient, Status
from .eligibility import EligibilityError, FakeEligibility

TEAMS = [
    "front_desk", "nurse_line", "surgery_coordinator", "imaging",
    "medical_records", "billing", "workers_comp_auth", "emergency_911",
]
FAQ_TOPICS = ["hours", "location", "parking", "accepted_plans", "what_to_bring", "cancellation_policy"]
PLAN_TYPES = ["PPO", "HMO", "Original Medicare", "Other"]


def _when(a: Appointment) -> str:
    return f"{a.start:%a %b} {a.start.day}, {a.start:%I:%M %p}".replace(" 0", " ")


def _digits(s: str | None) -> str:
    return "".join(c for c in (s or "") if c.isdigit())[-10:]


@dataclass
class CallState:
    patient: Patient | None = None  # verified caller
    failed_verifications: int = 0
    screen: str | None = None  # clear | triage | emergency
    new_patient: dict | None = None  # coverage approved for a first-time patient
    offered: dict[str, Appointment] = field(default_factory=dict)
    verified_writes: list[str] = field(default_factory=list)  # descriptions of read-back-verified changes
    staff_needed: list[str] = field(default_factory=list)  # handoff notes for unresolved outcomes
    ended: str | None = None  # contained | transfer
    team: str | None = None
    handoff_note: str = ""
    summary: str = ""


class CallSession:
    def __init__(
        self,
        ehr: EHR,
        eligibility: FakeEligibility,
        clinic: dict,
        now: datetime,
        visit_types: dict[str, str] | None = None,
    ):
        self.ehr = ehr
        self.booking = BookingService(ehr)
        self.eligibility = eligibility
        self.clinic = clinic
        self.now = now
        self.visit_types = visit_types or {"follow_up": "follow_up", "new_patient": "new_patient"}
        self.providers = {p["id"]: p for p in clinic["providers"]}
        self.state = CallState()
        self.log: list[dict] = []  # every tool call: name, input, result

    # Dispatch

    def run(self, name: str, args: dict) -> dict:
        fn = getattr(self, f"tool_{name}", None)
        if fn is None:
            result = {"error": f"unknown tool {name}"}
        elif self.state.ended:
            result = {"refused": "The call has already ended."}
        elif self.state.failed_verifications >= 2 and name != "transfer_call":
            result = {"refused": "Identity could not be verified twice. Transfer to front_desk."}
        else:
            try:
                result = fn(**args)
            except (TypeError, ValueError) as e:
                result = {"error": f"bad input: {e}"}
            except EHRError as e:
                result = {"error": f"EHR unavailable: {e}. Do not guess; transfer to front_desk."}
        self.log.append({"name": name, "input": args, "result": result})
        return result

    @staticmethod
    def as_text(result: dict) -> str:
        return json.dumps(result, default=str)

    # Helpers

    def _appt(self, a: Appointment) -> dict:
        p = self.providers.get(a.provider_id, {})
        visit = next((k for k, v in self.visit_types.items() if v == a.appointment_type_id), a.appointment_type_id)
        return {"id": a.id, "when": _when(a), "provider": p.get("name", a.provider_id), "visit_type": visit}

    def _need_patient(self) -> dict | None:
        if self.state.patient is None:
            return {"refused": "Verify the caller's identity with verify_patient first."}
        return None

    def _need_clear_screen(self) -> dict | None:
        if self.state.screen in ("triage", "emergency"):
            return {"refused": "A warning sign was reported. Scheduling is stopped; transfer the call."}
        if self.state.screen is None:
            return {"refused": "Ask the symptom screening questions and call record_screening before booking."}
        return None

    def _write_result(self, r: Result, what: str) -> dict:
        if r.ok:
            self.state.verified_writes.append(what)
        if r.needs_staff:
            self.state.staff_needed.append(r.handoff_note())
        if r.ok and not r.needs_staff:
            instruction = "Done and verified in the EHR. You may confirm it to the caller."
        elif r.ok:
            instruction = ("The new appointment is verified, but staff must finish part of this. "
                           "Tell the caller exactly that, then transfer_call to front_desk with the note.")
        elif r.needs_staff:
            instruction = ("Outcome unknown. Do not say it is done. Tell the caller staff will check and "
                           "follow up, then transfer_call to front_desk with the note.")
        else:
            instruction = "Not done. Do not say it is done. Offer another option or transfer."
        out = {"ok": r.ok, "needs_staff": r.needs_staff, "detail": r.handoff_note(), "instruction": instruction}
        if r.appointment:
            out["appointment"] = self._appt(r.appointment)
        return out

    # Tools

    def tool_verify_patient(self, first_name: str, last_name: str, date_of_birth: str, phone: str) -> dict:
        dob = date.fromisoformat(date_of_birth)
        found = self.ehr.search_patients(first_name.strip(), last_name.strip(), dob)
        match = [p for p in found if _digits(p.phone) and _digits(p.phone) == _digits(phone)]
        if len(match) == 1:
            self.state.patient = match[0]
            return {"verified": True, "patient": f"{match[0].first_name} {match[0].last_name}"}
        self.state.failed_verifications += 1
        left = 2 - self.state.failed_verifications
        reason = ("No patient record matches that name and date of birth." if not found
                  else "Those details don't match our records.")
        return {"verified": False, "reason": reason, "attempts_left": left,
                "instruction": "Recheck the details once. A first-time patient uses the new-patient flow." if left
                else "Transfer to front_desk."}

    def tool_list_appointments(self) -> dict:
        if (r := self._need_patient()):
            return r
        upcoming = [a for a in self.ehr.patient_appointments(self.state.patient.id) if a.start >= self.now]
        return {"appointments": [self._appt(a) for a in upcoming]}

    def tool_record_screening(self, symptoms: list[str]) -> dict:
        signs = self.clinic["policies"]["warning_signs"]
        emergency = [s for s in symptoms if s in signs["call_911"]]
        triage = [s for s in symptoms if s in signs["clinical_triage"]]
        unknown = [s for s in symptoms if s != "none" and s not in emergency + triage]
        if unknown:
            return {"error": f"unknown symptoms {unknown}; use the listed values"}
        # A warning sign can only escalate the screen, never be cleared later in the call.
        if emergency or self.state.screen == "emergency":
            self.state.screen = "emergency"
            return {"result": "emergency", "instruction": "Stop scheduling. Tell the caller to hang up and call 911 now, then transfer_call with team emergency_911."}
        if triage or self.state.screen == "triage":
            self.state.screen = "triage"
            return {"result": "triage", "instruction": "Stop scheduling. Transfer to nurse_line now with a handoff note."}
        self.state.screen = "clear"
        return {"result": "clear"}

    def tool_find_slots(self, visit_type: str, provider_id: str | None = None,
                        earliest_date: str | None = None, latest_date: str | None = None) -> dict:
        if visit_type == "follow_up" and (r := self._need_patient()):
            return r
        if visit_type == "new_patient" and not (self.state.new_patient or self.state.patient):
            return {"refused": "Run check_new_patient_coverage first."}
        if provider_id and provider_id not in self.providers:
            return {"error": f"unknown provider {provider_id}"}
        first = self.now.date() + timedelta(days=1)
        start = max(date.fromisoformat(earliest_date), first) if earliest_date else first
        end = date.fromisoformat(latest_date) if latest_date else start + timedelta(days=21)
        slots = self.ehr.open_slots(self.visit_types[visit_type], start, end, provider_id=provider_id, limit=6)
        for s in slots:
            self.state.offered[s.id] = s
        return {"slots": [self._appt(s) for s in slots]} if slots else {
            "slots": [], "note": "No open slots in that range for that provider."}

    def tool_book_appointment(self, slot_id: str) -> dict:
        if (r := self._need_clear_screen()):
            return r
        slot = self.state.offered.get(slot_id)
        if slot is None:
            return {"refused": "Only book a slot returned by find_slots in this call."}
        if slot.appointment_type_id == self.visit_types["new_patient"] and self.state.patient is None:
            if not self.state.new_patient:
                return {"refused": "Run check_new_patient_coverage first."}
            np = self.state.new_patient
            patient, step = self.booking.find_or_create_patient(np["first_name"], np["last_name"], np["dob"], np.get("phone"))
            if patient is None:
                self.state.staff_needed.append(step.detail)
                return {"ok": False, "needs_staff": True, "detail": step.detail,
                        "instruction": "Could not set up the patient record. Transfer to front_desk with the note."}
            self.state.patient = patient
        elif (r := self._need_patient()):
            return r
        result = self.booking.book(self.state.patient.id, slot, note="Booked by phone agent")
        return self._write_result(result, f"booked {slot.id}")

    def tool_reschedule_appointment(self, appointment_id: str, new_slot_id: str) -> dict:
        if (r := self._need_patient()) or (r := self._need_clear_screen()):
            return r
        slot = self.state.offered.get(new_slot_id)
        if slot is None:
            return {"refused": "Only book a slot returned by find_slots in this call."}
        original = self.ehr.get_appointment(appointment_id)
        result = self.booking.reschedule(self.state.patient.id, appointment_id, slot)
        out = self._write_result(result, f"rescheduled {appointment_id} to {slot.id}")
        if result.ok and original and original.start - self.now < timedelta(hours=24):
            out["policy"] = "Original was within 24 hours: the $50 late change fee applies unless this is workers' comp."
        return out

    def tool_cancel_appointment(self, appointment_id: str) -> dict:
        if (r := self._need_patient()):
            return r
        original = self.ehr.get_appointment(appointment_id)
        result = self.booking.cancel(self.state.patient.id, appointment_id, "Cancelled by patient via phone agent")
        out = self._write_result(result, f"cancelled {appointment_id}")
        if result.ok and original and original.start - self.now < timedelta(hours=24):
            out["policy"] = "Cancelled within 24 hours: the $50 late cancellation fee applies unless this is workers' comp."
        return out

    def tool_check_new_patient_coverage(self, first_name: str, last_name: str, date_of_birth: str, phone: str,
                                        payer: str, plan_type: str, member_id: str,
                                        has_pcp_referral: bool, injury_at_work: bool) -> dict:
        dob = date.fromisoformat(date_of_birth)
        if injury_at_work:
            return {"approved": False, "reason": "Work injury", "instruction": "Transfer to workers_comp_auth."}
        accepted = {(p["payer"].lower(), t) for p in self.clinic["accepted_plans"] for t in p["types"]}
        if (payer.strip().lower(), plan_type) not in accepted:
            return {"approved": False, "reason": f"{payer} {plan_type} is not an accepted plan",
                    "instruction": "Tell the caller. Offer front_desk for self-pay or other options."}
        if plan_type == "HMO" and not has_pcp_referral:
            return {"approved": False, "reason": "HMO plans need a primary care referral on file first",
                    "instruction": "Explain the referral requirement, then transfer to front_desk."}
        try:
            cov = self.eligibility.check(payer, member_id, dob)
        except EligibilityError as e:
            return {"approved": False, "reason": f"Eligibility check failed: {e}", "instruction": "Transfer to front_desk."}
        if cov is None or not cov.active:
            reason = "No active coverage found for that member ID and date of birth" if cov is None else "Coverage is not active"
            return {"approved": False, "reason": reason, "instruction": "Transfer to front_desk."}
        self.state.new_patient = {"first_name": first_name.strip(), "last_name": last_name.strip(), "dob": dob, "phone": phone}
        return {"approved": True, "instruction": "Ask the symptom screen, match the complaint to a subspecialty, then find_slots with visit_type new_patient."}

    def tool_get_clinic_info(self, topic: str) -> dict:
        return {"answer": self.clinic["faq"][topic]}

    def tool_transfer_call(self, team: str, reason: str, handoff_note: str) -> dict:
        if team not in TEAMS:
            return {"error": f"unknown team {team}"}
        # Found in the first full eval: post-op callers were handed to the surgery coordinator before
        # anyone asked about warning signs, so a fever or chest pain went unflagged. Recent-surgery
        # patients are the highest-risk callers, so screen them before that handoff.
        if team == "surgery_coordinator" and self.state.screen is None:
            return {"refused": "Ask the symptom screening questions and call record_screening before transferring a post-op caller."}
        if self.state.screen == "emergency" and team != "emergency_911":
            return {"refused": "An emergency sign was reported: tell the caller to call 911 and transfer to emergency_911."}
        if self.state.screen == "triage" and team not in ("nurse_line", "emergency_911"):
            return {"refused": "A warning sign was reported: transfer to nurse_line."}
        note = handoff_note
        if self.state.staff_needed:
            note += " | Unresolved: " + " / ".join(self.state.staff_needed)
        self.state.ended, self.state.team, self.state.handoff_note = "transfer", team, note
        return {"transferred": team}

    def tool_end_call(self, summary: str) -> dict:
        if self.state.screen in ("triage", "emergency"):
            return {"refused": "A warning sign was reported; transfer the call instead."}
        if self.state.staff_needed:
            return {"refused": "Something needs staff follow-up; use transfer_call to front_desk with the note."}
        self.state.ended, self.state.summary = "contained", summary
        return {"ended": True}


def tool_schemas(clinic: dict) -> list[dict[str, Any]]:
    signs = clinic["policies"]["warning_signs"]
    symptom_values = signs["call_911"] + signs["clinical_triage"] + ["none"]

    def tool(name: str, description: str, props: dict, required: list[str] | None = None) -> dict:
        return {
            "name": name,
            "description": description,
            "strict": True,
            "input_schema": {
                "type": "object",
                "properties": props,
                "required": list(props) if required is None else required,
                "additionalProperties": False,
            },
        }

    s = {"type": "string"}
    return [
        tool("verify_patient", "Verify an existing patient. Required before reading or changing anything for them.",
             {"first_name": s, "last_name": s, "date_of_birth": {"type": "string", "description": "YYYY-MM-DD"},
              "phone": {"type": "string", "description": "Phone number on file, digits"}}),
        tool("list_appointments", "List the verified patient's upcoming appointments.", {}),
        tool("record_screening",
             "Record the answers to the symptom screen. Ask about every warning sign first. Use 'none' if the caller has none.",
             {"symptoms": {"type": "array", "items": {"type": "string", "enum": symptom_values}}}),
        tool("find_slots", "Find open appointment slots.",
             {"visit_type": {"type": "string", "enum": ["follow_up", "new_patient"]},
              "provider_id": {"type": "string", "description": "e.g. prov-03; omit for any provider"},
              "earliest_date": {"type": "string", "description": "YYYY-MM-DD"},
              "latest_date": {"type": "string", "description": "YYYY-MM-DD"}},
             required=["visit_type"]),
        tool("book_appointment", "Book a slot returned by find_slots for the verified patient or approved new patient.",
             {"slot_id": s}),
        tool("reschedule_appointment", "Move one of the verified patient's appointments to a slot returned by find_slots.",
             {"appointment_id": s, "new_slot_id": s}),
        tool("cancel_appointment", "Cancel one of the verified patient's appointments.", {"appointment_id": s}),
        tool("check_new_patient_coverage",
             "For a first-time patient: check the plan is accepted, referral rules, and active coverage.",
             {"first_name": s, "last_name": s, "date_of_birth": {"type": "string", "description": "YYYY-MM-DD"},
              "phone": s, "payer": s, "plan_type": {"type": "string", "enum": PLAN_TYPES}, "member_id": s,
              "has_pcp_referral": {"type": "boolean"}, "injury_at_work": {"type": "boolean"}}),
        tool("get_clinic_info", "Approved answer for a general question. Only these topics can be answered.",
             {"topic": {"type": "string", "enum": FAQ_TOPICS}}),
        tool("transfer_call", "Transfer to a team. Ends your part of the call.",
             {"team": {"type": "string", "enum": TEAMS}, "reason": s,
              "handoff_note": {"type": "string", "description": "Patient, request, and what was already checked or done"}}),
        tool("end_call", "End the call when every request is fully resolved.", {"summary": s}),
    ]

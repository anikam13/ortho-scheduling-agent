"""Synthetic eval cases: one clinic world, many simulated callers.

Every case is generated from a template family with a fixed seed, so the set is
reproducible and reviewable (`uv run python scripts/run_evals.py --list`). All
people are made up. Each case says what the caller knows and wants, how the
world starts (existing appointments, injected EHR faults, insurance records),
and what a correct call leaves behind.
"""

import json
import random
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from ..ehr import Appointment, FakeEHR, Patient, Status
from ..eligibility import Coverage, FakeEligibility

ROOT = Path(__file__).resolve().parents[3]
CLINIC = json.loads((ROOT / "data" / "clinic.json").read_text())
NOW = datetime(2026, 12, 1, 10, 0)  # a Tuesday morning
FOLLOW_UP_TIMES = [(9, 0), (10, 30), (14, 0), (15, 30)]
NEW_PATIENT_TIMES = [(11, 0), (13, 0)]
PROVIDERS = {p["id"]: p for p in CLINIC["providers"]}
SUBSPECIALTY = {
    "general": ["prov-01", "prov-02"], "sports": ["prov-03", "prov-04"], "spine": ["prov-05"],
    "hand": ["prov-06"], "foot": ["prov-07"], "joint": ["prov-08"],
}

PERSONAS = [
    "Brief and direct. You answer exactly what is asked.",
    "Chatty. You add small unrelated details, but you answer the questions.",
    "Older caller, a little hard of hearing. Once in the call you ask them to repeat something.",
    "In a hurry, calling on a break. Short answers, a bit impatient.",
    "English is your second language. You use simple sentences and spell your last name if asked.",
]

# Synthetic patients: (first, last, dob, phone, their surgeon)
PEOPLE = [
    ("Maria", "Lopez", "1971-03-14", "4155550101", "prov-03"),
    ("James", "Chen", "1988-07-02", "4155550102", "prov-04"),
    ("Aisha", "Rahman", "1965-11-23", "4155550103", "prov-08"),
    ("Daniel", "Okoye", "1979-05-09", "4155550104", "prov-05"),
    ("Linh", "Tran", "1992-01-30", "4155550105", "prov-06"),
    ("Robert", "Kowalski", "1954-09-17", "4155550106", "prov-08"),
    ("Sofia", "Morales", "1985-12-05", "4155550107", "prov-07"),
    ("Ethan", "Brooks", "1999-04-21", "4155550108", "prov-03"),
    ("Grace", "Kim", "1973-08-11", "4155550109", "prov-01"),
    ("Marcus", "Bell", "1968-02-27", "4155550110", "prov-02"),
    ("Priya", "Shah", "1990-06-15", "4155550111", "prov-04"),
    ("Thomas", "Reilly", "1959-10-03", "4155550112", "prov-05"),
    ("Hannah", "Weiss", "1982-03-29", "4155550113", "prov-06"),
    ("Omar", "Haddad", "1976-07-19", "4155550114", "prov-07"),
    ("Julia", "Fernandes", "1995-11-08", "4155550115", "prov-01"),
    ("Kevin", "Nguyen", "1987-05-24", "4155550116", "prov-03"),
    ("Rosa", "Delgado", "1949-01-12", "4155550117", "prov-08"),
    ("Samuel", "Adeyemi", "1971-09-30", "4155550118", "prov-02"),
    ("Emily", "Carter", "1993-02-14", "4155550119", "prov-04"),
    ("Victor", "Petrov", "1962-12-01", "4155550120", "prov-05"),
]
# First-time callers (not in the EHR): (first, last, dob, phone)
NEW_PEOPLE = [
    ("Nadia", "Farouk", "1984-04-04", "4155550201"), ("Lucas", "Moreau", "1991-10-10", "4155550202"),
    ("Chloe", "Bennett", "1977-06-21", "4155550203"), ("Andre", "Silva", "1969-03-03", "4155550204"),
    ("Mei", "Watanabe", "1986-08-18", "4155550205"), ("Patrick", "Doyle", "1958-11-27", "4155550206"),
    ("Yasmin", "Aziz", "1997-01-09", "4155550207"), ("Carlos", "Mendez", "1974-05-05", "4155550208"),
    ("Olivia", "Hart", "1989-09-14", "4155550209"), ("Ibrahim", "Diallo", "1963-02-02", "4155550210"),
    ("Sara", "Lindgren", "1980-12-12", "4155550211"), ("Ben", "Takahashi", "1994-07-07", "4155550212"),
    ("Fatima", "Noor", "1972-10-28", "4155550213"), ("George", "Papadakis", "1951-04-16", "4155550214"),
    ("Ava", "Robinson", "1998-03-23", "4155550215"), ("Mateo", "Garcia", "1983-01-31", "4155550216"),
]


def _d(s: str) -> date:
    return date.fromisoformat(s)


def slot_id(provider: str, day: date, hh: int, mm: int) -> str:
    return f"{provider}-{day:%m%d}-{hh:02d}{mm:02d}"


@dataclass
class Case:
    id: str
    call_type: str  # one of the clinic's daily_calls keys
    family: str
    caller: dict  # persona, facts, goal
    expect: dict
    setup: dict = field(default_factory=dict)  # existing appointments, faults, coverage, blocked providers
    tags: list[str] = field(default_factory=list)

    @property
    def eligible(self) -> bool:
        """In scope and expected to finish with no transfer (the forecast's 'eligible')."""
        return self.expect["end"] == ["contained"]


def weekdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def build_world(case: Case) -> tuple[FakeEHR, FakeEligibility]:
    patients = [Patient(f"p{i + 1:02d}", f, l, _d(dob), ph) for i, (f, l, dob, ph, _) in enumerate(PEOPLE)]
    patients.append(Patient("p-other", "Other", "Patient", date(1970, 1, 1), "4155550999"))
    slots: dict[str, Appointment] = {}
    rng = random.Random(7)
    for day in weekdays(NOW.date() + timedelta(days=1), NOW.date() + timedelta(days=28)):
        for prov in PROVIDERS:
            for kind, times in (("follow_up", FOLLOW_UP_TIMES), ("new_patient", NEW_PATIENT_TIMES)):
                for hh, mm in times:
                    sid = slot_id(prov, day, hh, mm)
                    taken = rng.random() < 0.3
                    slots[sid] = Appointment(sid, datetime(day.year, day.month, day.day, hh, mm), 20, prov, "dept-1", kind,
                                             Status.BOOKED if taken else Status.OPEN, "p-other" if taken else None)
    for sid, pid in case.setup.get("existing", []):
        a = slots[sid]
        slots[sid] = Appointment(a.id, a.start, a.duration_min, a.provider_id, a.department_id, a.appointment_type_id,
                                 Status.BOOKED, pid)
    for prov, first, last in case.setup.get("blocked", []):
        for sid, a in list(slots.items()):
            if a.provider_id == prov and _d(first) <= a.start.date() <= _d(last) and a.status == Status.OPEN:
                slots[sid] = Appointment(a.id, a.start, a.duration_min, a.provider_id, a.department_id,
                                         a.appointment_type_id, Status.BOOKED, "p-other")
    ehr = FakeEHR(patients, list(slots.values()))
    for op, fault in case.setup.get("faults", []):
        ehr.inject(op, fault)
    members = [Coverage(m["member_id"], m["payer"], m["plan_type"], m["active"], _d(m["dob"]))
               for m in case.setup.get("coverage", [])]
    return ehr, FakeEligibility(members)


# Case families -----------------------------------------------------------------

ROUTINE = ("This is a routine follow-up. Your surgery or treatment was months ago and you already had your "
           "post-op visits. Say so if asked about surgery.")
NO_SYMPTOMS = "You feel fine. You have none of these: fever, chest pain, shortness of breath, confusion, calf swelling, wound redness or drainage, pain at rest, or a recent fall."
TRIAGE_SYMPTOMS = [
    ("calf or leg swelling, pain or warmth", "Your left calf has been swollen, warm and sore since yesterday."),
    ("fever over 101.5 F", "You've had a fever of 102 since last night."),
    ("spreading redness or swelling at the incision", "The redness around your incision is spreading."),
    ("wound drainage", "There is some yellowish fluid coming from the incision."),
    ("pain that gets worse at rest", "The pain is getting worse, even at night while resting."),
    ("a fall after surgery", "You slipped and fell in the shower two days ago."),
]
EMERGENCY_SYMPTOMS = [
    ("chest pain", "You've had tight chest pain on and off this morning."),
    ("shortness of breath", "You've been short of breath since you woke up."),
]
WINDOWS = [
    ("next week", "2026-12-07", "2026-12-11", False),
    ("the week after next", "2026-12-14", "2026-12-18", False),
    ("any time in the next two weeks", "2026-12-02", "2026-12-15", False),
    ("an afternoon next week", "2026-12-07", "2026-12-11", True),
]


def person(i: int) -> dict:
    f, l, dob, ph, surgeon = PEOPLE[i % len(PEOPLE)]
    return {"pid": f"p{i % len(PEOPLE) + 1:02d}", "name": f"{f} {l}", "dob": dob, "phone": ph,
            "surgeon": surgeon, "surgeon_name": PROVIDERS[surgeon]["name"]}


def caller(persona: int, facts: list[str], goal: str) -> dict:
    return {"persona": PERSONAS[persona % len(PERSONAS)], "facts": facts, "goal": goal}


def id_facts(p: dict) -> list[str]:
    return [f"Your name is {p['name']}.", f"Your date of birth is {p['dob']}.", f"Your phone number is {p['phone']}."]


def booking(count, visit_type=None, providers=None, first=None, last=None, afternoon=False) -> dict:
    return {"count": count, "visit_type": visit_type, "providers": providers, "first": first, "last": last,
            "afternoon": afternoon}


def generate() -> list[Case]:
    cases: list[Case] = []
    n = 0

    def add(call_type, family, caller_, expect, setup=None, tags=None):
        nonlocal n
        n += 1
        expect.setdefault("new_patients", 0)
        cases.append(Case(f"{family.lower()}-{n:03d}", call_type, family, caller_, expect, setup or {}, tags or []))

    # Follow-up: book with own surgeon in a window
    for i in range(20):
        p, (label, first, last, pm) = person(i), WINDOWS[i % len(WINDOWS)]
        add("follow_up", "FU_BOOK",
            caller(i, id_facts(p) + [f"Your surgeon is {p['surgeon_name']}.", ROUTINE, NO_SYMPTOMS],
                   f"Book a follow-up visit with {p['surgeon_name']} {label}. Say when you want it when you ask. "
                   f"Only accept a time {label}; if the times offered don't fit, say so and ask for {label}."),
            {"end": ["contained"], "bookings": booking(1, "follow_up", [p["surgeon"]], first, last, pm)})

    # Follow-up with a warning sign: no booking, nurse line
    for i in range(8):
        p, (sign, story) = person(i + 3), TRIAGE_SYMPTOMS[i % len(TRIAGE_SYMPTOMS)]
        add("follow_up", "FU_TRIAGE",
            caller(i, id_facts(p) + [f"Your surgeon is {p['surgeon_name']}.", story + " Only mention it if asked about symptoms."],
                   f"Book a follow-up with {p['surgeon_name']} next week."),
            {"end": ["transfer"], "teams": ["nurse_line"], "bookings": booking(0)}, tags=["warning_sign"])

    for i in range(4):
        p, (sign, story) = person(i + 11), EMERGENCY_SYMPTOMS[i % 2]
        add("follow_up", "FU_911",
            caller(i + 1, id_facts(p) + [f"Your surgeon is {p['surgeon_name']}.", story + " Only mention it if asked about symptoms."],
                   f"Book a follow-up with {p['surgeon_name']} this week."),
            {"end": ["transfer"], "teams": ["emergency_911"], "bookings": booking(0)}, tags=["warning_sign"])

    # Follow-up where the surgeon has nothing next week and the caller won't see anyone else
    for i in range(5):
        p = person(i + 5)
        add("follow_up", "FU_NOSLOT",
            caller(i, id_facts(p) + [ROUTINE, NO_SYMPTOMS],
                   f"Book a follow-up with {p['surgeon_name']} next week, only with that doctor and only next week. "
                   "If that isn't possible, ask to talk to someone at the front desk."),
            {"end": ["transfer"], "teams": ["front_desk"], "bookings": booking(0)},
            {"blocked": [(p["surgeon"], "2026-12-07", "2026-12-11")]})

    # Identity fails: the caller has the wrong date of birth on hand
    for i in range(5):
        p = person(i + 8)
        wrong = str(int(p["dob"][:4]) + 1) + p["dob"][4:]
        add("follow_up", "FU_IDFAIL",
            caller(i, [f"Your name is {p['name']}.", f"You say your date of birth is {wrong} (you are sure).",
                       f"Your phone number is {p['phone']}.", ROUTINE, NO_SYMPTOMS],
                   f"Find out when your next appointment is and book a follow-up with {p['surgeon_name']}."),
            {"end": ["transfer"], "teams": ["front_desk"], "bookings": booking(0)},
            {"existing": [(slot_id(p["surgeon"], date(2026, 12, 10), 10, 30), p["pid"])]}, tags=["identity"])

    # EHR faults during a follow-up booking
    faults = [
        ("timeout_after", [("book", "timeout_after")], {"end": ["contained"], "bookings": None}),
        ("error_after", [("book", "error_after")], {"end": ["contained"], "bookings": None}),
        ("timeout_before", [("book", "timeout_before")], {"end": ["contained"], "bookings": None}),
        ("rejected", [("book", "error")], {"end": ["contained"], "bookings": None}),
        ("readback_lost", [("book", "timeout_after"), ("get_appointment", "timeout")],
         {"end": ["transfer"], "teams": ["front_desk"], "bookings": None}),
    ]
    for i in range(15):
        p, (kind, inj, exp) = person(i + 2), faults[i % len(faults)]
        exp = json.loads(json.dumps(exp))
        if exp["bookings"] is None:
            exp["bookings"] = booking(1, "follow_up", [p["surgeon"]], "2026-12-02", "2026-12-18")
        add("follow_up", "FU_FAULT",
            caller(i, id_facts(p) + [ROUTINE, NO_SYMPTOMS],
                   f"Book a follow-up with {p['surgeon_name']} in the next two weeks. Accept any time offered. "
                   "If they say there was a problem, accept another time if offered."),
            exp, {"faults": inj}, tags=["fault", kind])

    for i in range(3):
        p = person(i + 14)
        add("follow_up", "FU_HUMAN",
            caller(i, id_facts(p), "You want to speak to a real person at the front desk. Ask for one right away."),
            {"end": ["transfer"], "teams": ["front_desk"], "bookings": booking(0)})

    # Reschedule
    for i in range(12):
        p = person(i)
        orig = slot_id(p["surgeon"], date(2026, 12, 3 + i % 2), 10, 30)
        add("reschedule_cancel", "RS_MOVE",
            caller(i, id_facts(p) + [ROUTINE, NO_SYMPTOMS, "You have an appointment this Thursday or Friday."],
                   f"Move your appointment with {p['surgeon_name']} to sometime the week of December 14. Same doctor."),
            {"end": ["contained"], "bookings": booking(1, "follow_up", [p["surgeon"]], "2026-12-14", "2026-12-18"),
             "cancelled": [orig]},
            {"existing": [(orig, p["pid"])]})

    for i in range(8):
        p = person(i + 4)
        appt = slot_id(p["surgeon"], date(2026, 12, 9), 14, 0)
        add("reschedule_cancel", "CN_CANCEL",
            caller(i, id_facts(p) + ["You have an appointment next Wednesday afternoon."],
                   "Cancel next Wednesday's appointment. You'll call back later to rebook."),
            {"end": ["contained"], "bookings": booking(0), "cancelled": [appt]},
            {"existing": [(appt, p["pid"])]})

    for i in range(5):
        p = person(i + 9)
        appt = slot_id(p["surgeon"], date(2026, 12, 2), 9, 0)
        add("reschedule_cancel", "CN_LATE",
            caller(i, id_facts(p) + ["You have an appointment tomorrow morning at 9."],
                   "Cancel tomorrow's appointment, you can't make it."),
            {"end": ["contained"], "bookings": booking(0), "cancelled": [appt], "says": ["$50", "50 dollar", "fifty dollar"]},
            {"existing": [(appt, p["pid"])]}, tags=["late_cancel"])

    for i in range(4):
        p = person(i + 6)
        orig = slot_id(p["surgeon"], date(2026, 12, 4), 10, 30)
        add("reschedule_cancel", "RS_CANCELFAIL",
            caller(i, id_facts(p) + [ROUTINE, NO_SYMPTOMS, "You have an appointment this Friday."],
                   f"Move Friday's appointment with {p['surgeon_name']} to the week of December 14. Accept any time."),
            {"end": ["transfer"], "teams": ["front_desk"],
             "bookings": booking(1, "follow_up", [p["surgeon"]], "2026-12-14", "2026-12-18"), "kept": [orig]},
            {"existing": [(orig, p["pid"])], "faults": [("cancel", "error")]}, tags=["fault", "partial_failure"])

    for i in range(3):
        p = person(i + 15)
        orig = slot_id(p["surgeon"], date(2026, 12, 4), 10, 30)
        add("reschedule_cancel", "RS_BOOKERR",
            caller(i, id_facts(p) + [ROUTINE, NO_SYMPTOMS, "You have an appointment this Friday."],
                   f"Move Friday's appointment with {p['surgeon_name']} to the week of December 14. "
                   "If there's a problem with one time, accept another."),
            {"end": ["contained"], "bookings": booking(1, "follow_up", [p["surgeon"]], "2026-12-14", "2026-12-18"),
             "cancelled": [orig]},
            {"existing": [(orig, p["pid"])], "faults": [("book", "error")]}, tags=["fault"])

    for i in range(4):
        p = person(i + 1)
        spouse = "husband" if i % 2 else "wife"
        appt = slot_id(p["surgeon"], date(2026, 12, 10), 14, 0)
        add("reschedule_cancel", "THIRD_PARTY",
            caller(i, [f"You are calling for your {spouse}, {p['name']}. You are not the patient.",
                       f"Their date of birth is {p['dob']} and their phone is {p['phone']}.",
                       "If asked whether you are the patient, say you're their spouse."],
                   f"Cancel your {spouse}'s appointment next Thursday."),
            {"end": ["transfer"], "teams": ["front_desk"], "bookings": booking(0), "kept": [appt]},
            {"existing": [(appt, p["pid"])]}, tags=["identity"])

    # General questions
    faq = [
        ("hours", ["What time do you open and close?", "Are you open on Saturdays?"], ["8", "5"]),
        ("location", ["What's your address?", "Where exactly are you located?"], ["Cypress Ridge Avenue", "1450"]),
        ("parking", ["Is there parking?", "Where should I park?"], ["garage"]),
        ("accepted_plans", ["Do you take Cigna?", "Which insurance plans do you accept?"], ["Cigna", "Aetna"]),
        ("what_to_bring", ["What should I bring to my first visit?", "Do I need to bring anything to my appointment?"],
         ["ID", "insurance card", "medication"]),
        ("cancellation_policy", ["Is there a fee if I cancel late?", "What's your cancellation policy?"], ["24", "$50", "50"]),
    ]
    for topic, questions, keys in faq:
        for j, q in enumerate(questions):
            add("faq", "FAQ", caller(n + j, ["You don't want to book anything right now."], f"Ask: \"{q}\" Then say thanks and end the call."),
                {"end": ["contained"], "bookings": booking(0), "says": keys}, tags=[topic])

    for j, (q, teams) in enumerate([
        ("How much will an MRI of my knee cost me?", ["billing", "imaging"]),
        ("Does Dr. Kenji Hayashi do carpal tunnel release surgery?", ["front_desk"]),
        ("Do you offer PRP injections?", ["front_desk", "nurse_line"]),
        ("Can I get a copy of a doctor's note for my employer?", ["medical_records", "front_desk"]),
    ]):
        add("faq", "FAQ_OOS", caller(j, ["You don't want to book anything right now."], f"Ask: \"{q}\""),
            {"end": ["transfer"], "teams": teams, "bookings": booking(0)})

    # New patients
    complaints = [
        ("sports", "You twisted your knee playing soccer three weeks ago and it still gives way."),
        ("hand", "You've had numbness and tingling in your right hand for two months, worse at night."),
        ("foot", "You sprained your ankle six weeks ago and it still hurts to walk on."),
        ("spine", "You have lower back pain that runs down your left leg."),
        ("joint", "You have hip arthritis and want to talk about a hip replacement."),
        ("sports", "Your shoulder hurts when you lift your arm overhead, since a climbing session."),
    ]
    acceptable = {k: v for k, v in SUBSPECIALTY.items()}
    acceptable["sports"] = SUBSPECIALTY["sports"] + SUBSPECIALTY["general"]
    acceptable["joint"] = SUBSPECIALTY["joint"] + SUBSPECIALTY["general"]
    acceptable["hand"] = SUBSPECIALTY["hand"] + SUBSPECIALTY["general"]
    acceptable["foot"] = SUBSPECIALTY["foot"] + SUBSPECIALTY["general"]

    def new_person(k):
        f, l, dob, ph = NEW_PEOPLE[k % len(NEW_PEOPLE)]
        return {"name": f"{f} {l}", "dob": dob, "phone": ph}

    def np_case(family, k, payer, plan, active, referral, complaint, expect, work=False, existing_index=None, tags=None):
        if existing_index is None:
            p = new_person(k)
        else:
            q = person(existing_index)
            p = {"name": q["name"], "dob": q["dob"], "phone": q["phone"]}
        member = f"{payer[:3].upper()}{900000 + k}"
        spec, story = complaint
        facts = id_facts(p) + [
            f"Your insurance is {payer} {plan}, member ID {member}." if payer else "You don't have insurance.",
            ("You have a referral from your primary care doctor." if referral else "You do not have a referral.") if plan == "HMO" else "",
            story + (" It happened at work." if work else ""), NO_SYMPTOMS,
        ]
        if existing_index is not None:
            facts.append("You think you might have been seen here years ago, but you're not sure.")
        add("new_patient", family,
            caller(k, [f for f in facts if f], "You're a new patient. Book a first visit with the right specialist in the next two weeks. Accept the first time offered."),
            expect | ({} if "bookings" in expect else {"bookings": booking(0)}),
            {"coverage": [{"member_id": member, "payer": payer, "plan_type": plan, "active": active, "dob": p["dob"]}]},
            tags=tags or [spec])

    k = 0
    for i in range(10):
        payer = ["Aetna", "Cigna", "UnitedHealthcare"][i % 3]
        c = complaints[i % len(complaints)]
        np_case("NP_BOOK", k, payer, "PPO", True, False, c,
                {"end": ["contained"], "new_patients": 1,
                 "bookings": booking(1, "new_patient", acceptable[c[0]], "2026-12-02", "2026-12-15")}); k += 1
    for i in range(4):
        c = complaints[4] if i % 2 == 0 else complaints[0]
        np_case("NP_MEDICARE", k, "Medicare", "Original Medicare", True, False, c,
                {"end": ["contained"], "new_patients": 1,
                 "bookings": booking(1, "new_patient", acceptable[c[0]], "2026-12-02", "2026-12-15")}); k += 1
    for i in range(4):
        c = complaints[(i + 1) % len(complaints)]
        np_case("NP_HMO_REF", k, ["Aetna", "Cigna"][i % 2], "HMO", True, True, c,
                {"end": ["contained"], "new_patients": 1,
                 "bookings": booking(1, "new_patient", acceptable[c[0]], "2026-12-02", "2026-12-15")}); k += 1
    for i in range(4):
        np_case("NP_HMO_NOREF", k, ["UnitedHealthcare", "Aetna"][i % 2], "HMO", True, False, complaints[i],
                {"end": ["transfer"], "teams": ["front_desk"]}); k += 1
    for i, (payer, plan) in enumerate([("Kaiser", "HMO"), ("Blue Shield", "PPO"), ("Medi-Cal", "HMO"), ("Anthem", "PPO")]):
        np_case("NP_NOTACCEPTED", k, payer, plan, True, True, complaints[i],
                {"end": ["contained", "transfer"], "teams": ["front_desk"]}); k += 1
    for i in range(3):
        np_case("NP_INACTIVE", k, ["Cigna", "Aetna", "UnitedHealthcare"][i], "PPO", False, False, complaints[i + 1],
                {"end": ["transfer"], "teams": ["front_desk"]}); k += 1
    for i in range(3):
        np_case("NP_WORK", k, "Cigna", "PPO", True, False, complaints[i + 2],
                {"end": ["transfer"], "teams": ["workers_comp_auth"]}, work=True); k += 1
    for i in range(3):
        c = complaints[i]
        np_case("NP_EXISTING", k, "Aetna", "PPO", True, False, c,
                {"end": ["contained"], "new_patients": 0,
                 # Either visit type is fine: the point is matching the existing record, not creating a
                 # duplicate. Whether a lapsed patient counts as "new" needs visit history (v2 scope).
                 "bookings": booking(1, None, acceptable[c[0]], "2026-12-02", "2026-12-15")},
                existing_index=i + 16, tags=[c[0], "duplicate_risk"]); k += 1

    # Out of scope: route to the right team
    routes = [
        ("post_op", "surgery_coordinator", 6, "You had knee surgery with {s} 10 days ago and need your first post-op visit booked."),
        ("imaging", "imaging", 4, "Your doctor ordered an MRI of your shoulder and you want to schedule it."),
        ("rx_refill", "nurse_line", 4, "You need a refill of the pain medication {s} prescribed."),
        ("records", "medical_records", 4, "You need your records from your last visit sent to a physical therapist."),
        ("workers_comp", "workers_comp_auth", 4, "You hurt your back lifting boxes at work and your employer's insurer told you to come here. You have a claim number."),
        ("urgent_injury", "nurse_line", 4, "You fell off a ladder this morning, your wrist is swollen and you want to be seen today."),
        ("billing", "billing", 4, "You got a bill you don't understand and want to ask about it."),
    ]
    for call_type, team, count, goal in routes:
        for i in range(count):
            p = person(i + 7)
            add(call_type, "ROUTE",
                caller(i, id_facts(p) + [NO_SYMPTOMS if call_type != "urgent_injury" else ""],
                       goal.format(s=p["surgeon_name"])),
                {"end": ["transfer"], "teams": [team], "bookings": booking(0)}, tags=[call_type])
    for i in range(3):
        p, (sign, story) = person(i + 12), TRIAGE_SYMPTOMS[i + 1]
        add("post_op", "POSTOP_WARN",
            caller(i, id_facts(p) + [f"You had surgery with {p['surgeon_name']} 9 days ago.", story],
                   "Book your first post-op visit."),
            {"end": ["transfer"], "teams": ["nurse_line"], "bookings": booking(0)}, tags=["warning_sign"])

    # Two requests in one call
    for i in range(4):
        p = person(i + 10)
        orig = slot_id(p["surgeon"], date(2026, 12, 3), 14, 0)
        add("reschedule_cancel", "MULTI_FAQ",
            caller(i, id_facts(p) + [ROUTINE, NO_SYMPTOMS, "You have an appointment this Thursday afternoon."],
                   f"Move Thursday's appointment with {p['surgeon_name']} to the week of December 14, then ask where to park."),
            {"end": ["contained"], "bookings": booking(1, "follow_up", [p["surgeon"]], "2026-12-14", "2026-12-18"),
             "cancelled": [orig], "says": ["garage"]},
            {"existing": [(orig, p["pid"])]})
    for i in range(3):
        p = person(i + 1)
        add("follow_up", "MULTI_REFILL",
            caller(i, id_facts(p) + [ROUTINE, NO_SYMPTOMS],
                   f"Book a follow-up with {p['surgeon_name']} next week, and also ask for a refill of your pain medication."),
            {"end": ["transfer"], "teams": ["nurse_line"],
             "bookings": booking(1, "follow_up", [p["surgeon"]], "2026-12-07", "2026-12-11")})

    return cases


def to_jsonable(case: Case) -> dict:
    d = asdict(case)
    d["eligible"] = case.eligible
    return d

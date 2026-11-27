# Customer brief: Cypress Ridge Orthopedics (fictional)

Cypress Ridge Orthopedics is a made-up outpatient practice in San Francisco. It stands in for a real customer so this project can follow a real deployment process without patient data. Everything about the clinic is fictional except where a source is cited.

## The clinic

- 8 surgeons across general orthopedics, sports medicine, spine, hand, foot and ankle, and joint replacement. The subspecialty mix follows the real mix of San Francisco orthopedic surgeons in the CMS NPI Registry (`data/providers/npi_orthopedics.json`, 186 providers). Names are made up.
- Front desk of 4 schedulers taking about 260 calls a day, Monday to Friday, 8am to 5pm.
- EHR with scheduling (target: athenahealth sandbox; fallback: HAPI FHIR server with Synthea patients).
- Accepted plans: Aetna, Cigna and UnitedHealthcare (PPO and HMO) and Original Medicare. These match the payers available in Stedi's eligibility test mode.

## The problem (assumed)

The front desk can't keep up at peak hours. Callers wait on hold, and simple calls such as moving a follow-up take staff time away from new patients, insurance questions and clinical requests. The practice wants an AI agent to answer every call, finish routine scheduling on its own, and hand everything else to the right team with notes so the caller never repeats themselves.

## Call mix (assumed, per day)

| Call type | Calls/day |
|---|---:|
| Follow-up visit | 46 |
| Reschedule or cancel | 40 |
| New patient | 42 |
| Post-op | 26 |
| Imaging | 18 |
| General questions | 16 |
| Prescription refill | 14 |
| Medical records | 12 |
| Workers' comp | 18 |
| Urgent injury | 10 |
| Billing | 18 |
| **Total** | **260** |

## Policies the agent must follow

Modeled on public policies from real orthopedic practices:

- **Referrals:** HMO patients need a primary care referral before a new-patient visit ([Orthopedics RI](https://orthopedicsri.com/?p=13631), [UT Southwestern](https://www.utsouthwestern.edu/departments/orthopaedic-surgery/patient-care/)).
- **Imaging:** new patients bring prior X-ray, CT or MRI on CD with the written report ([UCLA Health](https://uclahealth.org/medical-services/ortho/appointments/new-patients), [Boston Medical Center](https://www.bmc.org/departments/orthopedic-surgery/frequently-asked-questions.md)).
- **Cancellations:** 24 hours' notice; later cancellations and no-shows are charged $50 ([HSS](https://www.hss.edu/patient-care/patient-rights/no-show-late-cancellation-policy)). Workers' comp patients are exempt ([The Steadman Clinic](https://www.thesteadmanclinic.com/no-show-policy)).
- **Workers' comp:** claim information and authorization before the first visit.
- **Post-op:** first visit 10 to 14 days after surgery ([University of Iowa Health Care](https://uihc.org/educational-resources/shoulder-replacement-follow-ups-and-emergencies)); later visits follow the surgeon's return instructions.
- **Warning signs:** fever over 101.5 F, spreading redness or swelling, wound drainage, leg swelling or warmth, worsening pain at rest go to clinical triage; chest pain, shortness of breath or confusion means call 911 ([U of U Health](https://healthcare.utah.edu/orthopaedics/specialties/joint-replacement/patient-guide/long-term-care), [UMass Memorial](https://ummhealth.org/health-library/after-hip-replacement-when-to-call-your-surgeon)).

Machine-readable version: `data/clinic.json`.

## What the practice cares about

1. No patient is told they are booked unless the booking is in the EHR.
2. No appointment is lost or double-booked.
3. Anyone with a warning sign reaches a clinician.
4. Callers can always ask for a person.
5. Routine scheduling stops reaching the front desk.

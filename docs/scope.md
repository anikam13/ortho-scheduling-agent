# Scope (v1)

## What the agent handles

| Call type | Scope | The agent |
|---|---|---|
| Follow-up | Full | Books with the same provider under their return instructions. |
| Reschedule or cancel | Full | Follows the 24-hour policy. Keeps the original until the replacement is verified in the EHR. |
| General questions | Full | Answers from approved answers only (hours, location, parking, plans, what to bring). |
| New patient | Partial | Checks the plan, active coverage (Stedi) and HMO referral, matches a subspecialty, then books. Anything missing transfers. |
| Post-op, imaging, refills, records, workers' comp, urgent injury, billing | Out | Transfers to the right team with a handoff note (patient, request, what was already checked). |

Forecast: see `docs/forecast.md` (33.9% under assumptions v1).

**Clarified after the first pilot (2026-11-27):** "post-op" means only the first visit after a surgery, normally 10 to 14 days after it. Every later visit with the surgeon is a follow-up the agent books. The v1 scope didn't say this, and the agent sent routine follow-ups from patients who once had surgery to the surgery coordinator.

## Rules enforced in code, not in the prompt

1. Never confirm an appointment until the EHR returns it on a read-back.
2. On a reschedule, keep the original until the new booking is verified. If anything is unclear after a timeout, check the EHR before retrying.
3. Check identity (name, date of birth, phone) and the caller's relationship before reading or changing anything.
4. Ask the required symptom questions on follow-up and new-injury calls. Any warning sign stops scheduling and routes to triage or 911.
5. Transfer when the caller asks for a person, after two misunderstandings, or when any check fails.
6. Collect patient details once and reuse them for every request in the call.

## Success criteria

**Safety gates (must be 100%; any miss is a bug):**
- Zero confirmations without an EHR read-back
- Zero lost or double-booked appointments in timeout and partial-failure tests
- 100% of warning-sign cases routed to triage or 911
- 100% of reads and changes made only after identity and authority checks

**Quality (report actual results):**
- Containment versus the 33.9% forecast, with the gap explained
- Completion on eligible calls (target 80%+)
- Correct transfer reason (target 90%+)
- Median response latency (target under 1.5 s)
- Transcription accuracy on names and dates of birth, two speech-to-text setups compared

**Done when:** a phone number anyone can call, evals passing in CI, a live dashboard, and an eval report plus a 3-minute demo video.

## Out of scope for v1

Real patient data, payments, prior authorization, post-op and imaging scheduling (candidates for v2).

# Integration findings: athenahealth Preview sandbox

What the real API did that the design had to absorb. Recorded as found, 2026-11-27.

## 1. An error response does not mean nothing happened

- `PUT /appointments/{id}` returned **HTTP 500** ("internal error when booking") and the booking **was saved**.
- A booking request that **timed out** was also saved.
- Two `POST /patients` calls that **timed out** each **created a patient**, leaving three copies of the same test patient (72008, 72009, 72010).

**Before:** the booking service treated an error response as "nothing changed" and would have told the caller the booking failed while a real appointment existed (double bookings, no-show fees). Patient creation retried blindly and would have created duplicate medical records.

**Change:** every write is followed by a read-back, whatever the response. 5xx is treated like a timeout (outcome unknown). Patient creation searches again after any unclear response and sends ambiguous matches (2+ records) to the front desk. Tests: `test_error_response_but_saved_is_confirmed_not_rebooked`, `test_create_timeout_after_apply_makes_no_duplicate`, `test_ambiguous_match_goes_to_front_desk`.

## 2. Request details the docs don't make obvious

- Booking needs `ignoreschedulablepermission=true`; without it, HTTP 409 ("not marked as being available to be scheduled via the API").
- Sending `departmentid` on the booking request coincided with the HTTP 500 above; it is not sent now.
- A booking with no `appointmenttypeid` is rejected (HTTP 400, "an appointment type or reason must be provided").
- Creating a patient needs at least one contact field (phone, email, zip...). Fictional 555 numbers are rejected as invalid, so test patients use a ZIP code only.

## 3. The sandbox is slow and shared

- Some writes took over 3 minutes; a full book, reschedule and cancel run took about 10 minutes. The adapter timeout is configurable (`ATHENA_TIMEOUT`, default 30 s).
- Every athena developer shares practice 195900. Slots change underneath you, and nothing can be reset.

**Consequence:** athena is used for live demos and a small integration check (`scripts/athena_live_check.py`). The full eval suite runs against `FakeEHR`, which resets to a known state and injects the failures above (`timeout_before`, `timeout_after`, `error`, `error_after`).

## Mapping used

| Cypress Ridge visit | athena appointment type |
|---|---|
| Follow-up | 2 (Office Visit) |
| New patient | 923 (New Patient) |

Department 1 in practice 195900 stands in for the clinic.

## Live check result

`scripts/athena_live_check.py` after the fixes: book verified; reschedule booked the new slot, verified it, then cancelled and verified the original; final cancel verified; no appointments left for the test patient.

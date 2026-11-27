# Containment forecast (assumptions v1)

A call is contained only if every request in it is resolved with no transfer, callback or promised staff follow-up.

| Call type | Scope | Calls/day | Eligible | Completion | Contained/day |
|---|---|---:|---:|---:|---:|
| follow_up | full | 46 | 80% | 85% | 31.3 |
| reschedule_cancel | full | 40 | 85% | 90% | 30.6 |
| faq | full | 16 | 80% | 95% | 12.2 |
| new_patient | partial | 42 | 45% | 75% | 14.2 |

**Forecast: 88.2 of 260 calls/day = 33.9% containment.**

## Sensitivity

- Every completion rate 5 points lower: 32.0%
- Every completion rate 5 points higher: 35.9%
- Without new-patient booking: 28.5%

Out of scope in v1 (transfer with a handoff note): post_op (26), imaging (18), rx_refill (14), records (12), workers_comp (18), urgent_injury (10), billing (18).

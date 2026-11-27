# Ortho scheduling agent

A voice agent that answers calls for an orthopedic clinic, books and changes appointments in the EHR, and hands everything else to the right team. Built as a mock customer deployment: scope and forecast first, then build, then measure against the forecast.

**Data:** the clinic (Cypress Ridge Orthopedics) is fictional and every patient is synthetic. Real pieces: CMS NPI Registry provider data, policies modeled on public clinic policies, and (planned) the athenahealth scheduling sandbox and Stedi's eligibility test mode. No real patient data is used anywhere.

## Docs

- [Customer brief](docs/customer-brief.md): the clinic, call mix, policies and what the practice cares about
- [Scope](docs/scope.md): what the agent handles, rules enforced in code, success criteria
- [Forecast](docs/forecast.md): expected containment and sensitivity (generated)

## Scripts

```bash
python3 scripts/fetch_providers.py "San Francisco" CA   # real orthopedic surgeons from the NPI Registry
python3 scripts/forecast.py                            # regenerate docs/forecast.md
```

## Plan

1. Brief, scope and forecast (done). Freeze the forecast before the first eval run.
2. EHR and eligibility: athenahealth sandbox (fallback: HAPI FHIR + Synthea in Docker), Stedi test mode.
3. Agent tools and booking logic with the rules in `docs/scope.md`, tested over text first.
4. Simulated-caller eval suite (200 to 300 cases across call types and edge cases), run in CI.
5. Voice, deployment and dashboard.
6. Change request #1 mid-build: update rules, tests and forecast, and report before and after.
7. Eval report and demo video.

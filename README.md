# Ortho scheduling agent

A voice agent that answers calls for an orthopedic clinic, books and changes appointments in the EHR, and hands everything else to the right team. Built as a mock customer deployment: scope and forecast first, then build, then measure against the forecast.

**Data:** the clinic (Cypress Ridge Orthopedics) is fictional and every patient is synthetic. Real pieces: CMS NPI Registry provider data, policies modeled on public clinic policies, and (planned) the athenahealth scheduling sandbox and Stedi's eligibility test mode. No real patient data is used anywhere.

## Results so far

187 simulated calls, graded on the EHR's end state with no model judge: 172 pass (92.0%). Projected containment is 36.0% against a 33.9% forecast frozen before the first run. Details in [eval findings](docs/eval-findings.md).

![Completion versus forecast](docs/img/completion-vs-forecast.png)

The eval found one real safety gap: post-op callers were handed to the surgery coordinator before the symptom screen. The screen is now required in code before that transfer.

![Run 1 versus v1 on the affected calls](docs/img/v1-before-after.png)

## Docs

- [Customer brief](docs/customer-brief.md): the clinic, call mix, policies and what the practice cares about
- [Scope](docs/scope.md): what the agent handles, rules enforced in code, success criteria
- [Forecast](docs/forecast.md): expected containment and sensitivity (generated)
- [Integration findings](docs/integration-findings.md): what the athenahealth sandbox actually did, and what changed because of it
- [Evals](docs/evals.md): simulated-caller cases, grading, and how results compare with the forecast
- [Eval findings](docs/eval-findings.md): what each run found and what changed

## Scripts

```bash
uv sync
uv run pytest                                          # booking rules against the in-memory EHR
uv run python scripts/athena_live_check.py             # book, reschedule, cancel on the athena sandbox (slow)
uv run python scripts/run_evals.py --list               # write the eval cases to evals/cases.md
uv run python scripts/run_evals.py --limit 10           # simulated calls against the agent (Claude API)
uv run python scripts/eval_report.py                   # docs/eval-report.md
uv run --with matplotlib python scripts/make_charts.py # docs/img/*.png from the results
python3 scripts/fetch_providers.py "San Francisco" CA   # real orthopedic surgeons from the NPI Registry
python3 scripts/forecast.py                            # regenerate docs/forecast.md
```

Copy `.env.example` to `.env` and add athenahealth Preview credentials for the live check and an Anthropic API key for the evals.

## Code

- `src/ortho_agent/ehr/`: one EHR interface with two backends, `AthenaEHR` (live sandbox) and `FakeEHR` (resettable, with failure injection)
- `src/ortho_agent/booking.py`: booking, rescheduling, cancelling and patient lookup with the safety rules enforced in code

## Plan

1. Brief, scope and forecast (done). Freeze the forecast before the first eval run.
2. EHR: athenahealth Preview sandbox working for patient search, booking, rescheduling and cancelling (done). Stedi eligibility next.
3. Booking layer with the rules in `docs/scope.md` (done, 17 tests). Agent and tools over text (built).
4. Simulated-caller eval suite: 187 cases, deterministic graders, CI workflow. Baseline run and v1 fix done (see results above).
5. Voice, deployment and dashboard.
6. Change request #1 mid-build: update rules, tests and forecast, and report before and after.
7. Eval report and demo video.

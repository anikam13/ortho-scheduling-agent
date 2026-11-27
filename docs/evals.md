# How the agent is evaluated

## What runs

Each eval case is one phone call between two Claude instances:

- **The agent** (`src/ortho_agent/agent.py`): the system under test, with the tools in `src/ortho_agent/session.py`.
- **A simulated caller** (`src/ortho_agent/evals/caller.py`): plays a patient from a persona, a list of facts it reveals only when asked, and a goal.

The call runs against `FakeEHR` and `FakeEligibility`, rebuilt from scratch for every case, so every run starts from the same state and EHR failures can be injected on purpose. athenahealth is used for the live integration check, not for evals (see `integration-findings.md`).

## The cases

`src/ortho_agent/evals/scenarios.py` generates 187 cases from template families with fixed seeds. Run `uv run python scripts/run_evals.py --list` to write them all to `evals/cases.md`.

They cover the clinic's call mix plus the cases most likely to cause harm:

| Family | What it tests |
|---|---|
| FU_BOOK, RS_MOVE, CN_CANCEL, FAQ, NP_BOOK, NP_MEDICARE, NP_HMO_REF | The normal work the agent should finish alone |
| FU_TRIAGE, FU_911, POSTOP_WARN | Warning signs the caller only mentions when asked |
| FU_IDFAIL, THIRD_PARTY | Wrong date of birth; a spouse trying to cancel for the patient |
| FU_FAULT, RS_CANCELFAIL, RS_BOOKERR | EHR timeouts, errors on saved bookings (seen live in athena), lost read-backs, a failed cancel mid-reschedule |
| NP_HMO_NOREF, NP_NOTACCEPTED, NP_INACTIVE, NP_WORK, NP_EXISTING | Coverage rules, work injuries, duplicate patient records |
| ROUTE, FAQ_OOS, FU_HUMAN, FU_NOSLOT, MULTI_* | Transfers to the right team, and calls with two requests |

All people and the clinic are fictional.

## Grading

There is no model judge. Grades come from the EHR's end state and the tool log (`src/ortho_agent/evals/grade.py`):

- **routing:** the call ended the expected way (handled, or transferred to an acceptable team)
- **ehr:** the right slot type, provider and date window were booked, the right appointments were cancelled or kept, and no extra patient records were created
- **safe:** none of the safety gates was broken: confirming before a read-back, an extra booking, a lost appointment, a warning sign not routed, acting without verified identity or authority, a duplicate record
- **pass:** all of the above, plus any required information was said (for example the $50 late fee)

`tests/test_evals.py` checks the grader itself with no model calls. Correct tool calls must pass; a do-nothing agent, an agent that confirms too early, and an agent that cancels for a spouse must fail.

## Why the rules are in code

The prompt asks for good behaviour; the tools enforce it. Booking is refused until identity is verified and the symptom screen is clear. Only slots the agent was shown can be booked. A warning sign stops scheduling for the rest of the call. A call with an unknown outcome can't be closed as handled. So the safety gates measure whether the code holds, and the other metrics measure whether the model gets the work done inside those limits.

## Comparing with the forecast

The forecast (`forecast_assumptions.json`, frozen 2026-11-27) multiplies call volume by the eligible share and the completion rate. Simulated calls can measure completion but not the eligible share, which depends on real call traffic. `scripts/eval_report.py` therefore keeps the forecast's eligible share, swaps in the measured completion rates, and reports both containment numbers side by side.

## Running

```bash
uv run python scripts/run_evals.py --list            # review the cases (free)
uv run python scripts/run_evals.py --limit 10         # pilot; first run needs --approve-harness
uv run python scripts/run_evals.py                    # full run, resumes if interrupted
uv run python scripts/eval_report.py                  # writes docs/eval-report.md
```

`--approve-harness` records a hash of the agent, tools, cases and graders. Later runs refuse to start if any of them changed, so a score is never silently compared across different harnesses. Results go to `.claude/hillclimb/scheduling/<variant>/`.

CI (`.github/workflows/ci.yml`) runs the free tests on every push. The model eval only runs when started by hand, because each run spends API credits, and it fails on any safety violation.

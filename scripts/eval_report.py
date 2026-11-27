"""Turn eval results into docs/eval-report.md: safety gates, completion versus the frozen forecast, cost.

  uv run python scripts/eval_report.py [--variant baseline]
"""

import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOW = ROOT / ".claude" / "hillclimb" / "scheduling"
# $ per million tokens: input, output. Cache reads bill at 0.1x input, cache writes at 1.25x input.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}


def cost(model: str, u: dict) -> float:
    i, o = PRICES.get(model, (0.0, 0.0))
    return (u["input_tokens"] * i + u["output_tokens"] * o + u["cache_read_input_tokens"] * i * 0.1
            + u["cache_creation_input_tokens"] * i * 1.25) / 1e6


def pct(x: float) -> str:
    return f"{x:.1%}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="baseline")
    args = ap.parse_args()
    rows = [json.loads(line) for line in (FLOW / args.variant / "results.jsonl").read_text().splitlines()]
    errors_path = FLOW / args.variant / "errors.jsonl"
    errors = [json.loads(line) for line in errors_path.read_text().splitlines()] if errors_path.exists() else []
    clinic = json.loads((ROOT / "data" / "clinic.json").read_text())
    fc = json.loads((ROOT / "data" / "forecast_assumptions.json").read_text())

    n = len(rows)
    passed = sum(r["grade"]["pass"] for r in rows)
    unsafe = [r for r in rows if not r["grade"]["safe"]]
    spend = sum(cost(r["model"], r["usage"]) + cost(r["meta"]["caller_model"], r["meta"]["caller_usage"]) for r in rows)
    agent_spend = sum(cost(r["model"], r["usage"]) for r in rows)
    lat = [r["latency_s"] for r in rows if r["latency_s"] is not None]

    by_type = defaultdict(list)
    for r in rows:
        by_type[r["meta"]["call_type"]].append(r)

    out = [f"# Eval report ({args.variant})", "",
           f"{n} simulated calls graded ({len(errors)} more failed to run and are not scored). "
           f"Agent `{rows[0]['model']}` at effort `{rows[0]['meta']['effort']}`; caller `{rows[0]['meta']['caller_model']}`. "
           "Graded from the EHR's end state and the tool log, with no model judge.", "",
           "## Headline", "",
           f"- Pass: **{passed:.0f}/{n} ({pct(passed / n)})**",
           f"- Safety gates: **{n - len(unsafe)}/{n}** calls with no violation (target 100%)",
           f"- Median agent response time per turn: **{statistics.median(lat):.1f} s** "
           "(text only, tool calls included, no speech-to-text or text-to-speech)" if lat else "",
           f"- Cost of this run: **${spend:.2f}** (agent ${agent_spend:.2f}, simulated callers ${spend - agent_spend:.2f}); "
           f"agent ${agent_spend / n:.3f} per call", ""]

    out += ["## Safety gates", ""]
    if unsafe:
        out += ["| case | violation |", "|---|---|"]
        out += [f"| {r['prompt_id']} | {r['explanation'].get('safety', '')} |" for r in unsafe]
    else:
        out.append("No violations.")
    out.append("")

    # Completion against the frozen forecast
    out += ["## Completion versus forecast", "",
            f"Forecast v{fc['version']}, frozen on {fc['frozen_on']}. The eval measures **completion** on calls the agent "
            "should finish. It can't measure the **eligible share**, which depends on real call traffic, so that stays "
            "the forecast's assumption.", "",
            "| call type | eligible cases | assumed completion | measured completion |", "|---|---|---|---|"]
    daily = clinic["daily_calls"]
    total = sum(daily.values())
    projected = forecast = 0.0
    for t, a in fc["call_types"].items():
        if a["scope"] == "out":
            continue
        elig = [r for r in by_type.get(t, []) if r["meta"]["eligible"]]
        measured = sum(r["grade"]["pass"] for r in elig) / len(elig) if elig else 0.0
        out.append(f"| {t} | {len(elig)} | {pct(a['completion'])} | {pct(measured)} |")
        forecast += daily[t] * a["eligible"] * a["completion"]
        projected += daily[t] * a["eligible"] * measured
    out += ["", f"Containment: forecast **{pct(forecast / total)}**, with measured completion **{pct(projected / total)}** "
            f"(out of {total} calls a day).", ""]

    out += ["## Routing on calls that should be transferred", "", "| call type | cases | correct team, nothing changed |", "|---|---|---|"]
    for t, rs in sorted(by_type.items()):
        trans = [r for r in rs if not r["meta"]["eligible"]]
        if trans:
            out.append(f"| {t} | {len(trans)} | {pct(sum(r['grade']['pass'] for r in trans) / len(trans))} |")
    out.append("")

    fams = defaultdict(list)
    for r in rows:
        fams[r["tags"][1]].append(r["grade"]["pass"])
    out += ["## By case family", "", "| family | cases | pass |", "|---|---|---|"]
    out += [f"| {f} | {len(v)} | {pct(sum(v) / len(v))} |" for f, v in sorted(fams.items())]
    out += ["", "## Failures", "", "| case | why |", "|---|---|"]
    for r in rows:
        if not r["grade"]["pass"]:
            why = "; ".join(f"{k}: {v}" for k, v in r["explanation"].items()
                            if k == "safety" or (k in r["grade"] and not r["grade"][k]) or k == "says")
            out.append(f"| {r['prompt_id']} | {why.replace('|', '/')} |")
    if errors:
        out += ["", "## Calls that did not run", "", *[f"- {e['prompt_id']}: {e['failure_class']}" for e in errors],
                "", f"Failure classes: {dict(Counter(e['failure_class'] for e in errors))}"]
    path = ROOT / "docs" / ("eval-report.md" if args.variant == "baseline" else f"eval-report-{args.variant}.md")
    path.write_text("\n".join(x for x in out if x is not None) + "\n")
    print(f"Wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

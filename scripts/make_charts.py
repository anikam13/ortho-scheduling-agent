"""Charts for the README and eval findings, drawn from the graded results on disk.

uv run --with matplotlib python scripts/make_charts.py
"""

import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FLOW = ROOT / ".claude" / "hillclimb" / "scheduling"
OUT = ROOT / "docs" / "img"

INK, MUTED, GRID = "#1f2328", "#6e7781", "#d0d7de"
BLUE, GRAY, RED, GREEN = "#2f6fdf", "#b8c0c8", "#cf3b3b", "#2a9d5c"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK, "xtick.color": MUTED,
    "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 150,
})


def load(variant):
    return [json.loads(line) for line in (FLOW / variant / "results.jsonl").read_text().splitlines()]


def family(r):
    return r["tags"][1]


def completion_vs_forecast(rows):
    fc = json.loads((ROOT / "data" / "forecast_assumptions.json").read_text())
    types = [t for t, a in fc["call_types"].items() if a["scope"] != "out"]
    by_type = defaultdict(list)
    for r in rows:
        if r["meta"]["eligible"]:
            by_type[r["meta"]["call_type"]].append(r)
    assumed = [fc["call_types"][t]["completion"] * 100 for t in types]
    measured = [100 * sum(r["grade"]["pass"] for r in by_type[t]) / len(by_type[t]) for t in types]
    ns = [len(by_type[t]) for t in types]

    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    x = range(len(types))
    w = 0.38
    ax.bar([i - w / 2 for i in x], assumed, w, color=GRAY, label="Forecast (frozen before any run)")
    ax.bar([i + w / 2 for i in x], measured, w, color=BLUE, label="Measured in eval")
    for i, (a, m) in enumerate(zip(assumed, measured)):
        ax.text(i - w / 2, a + 1.5, f"{a:.0f}%", ha="center", fontsize=8, color=MUTED)
        ax.text(i + w / 2, m + 1.5, f"{m:.0f}%", ha="center", fontsize=8, color=INK)
    ax.set_xticks(list(x), [f"{t.replace('_', ' ')}\n{n} calls" for t, n in zip(types, ns)])
    ax.set_ylim(0, 112)
    ax.set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_title("Completion on calls the agent should finish", loc="left", color=INK, fontsize=11, pad=26)
    ax.legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2)
    fig.tight_layout()
    fig.savefig(OUT / "completion-vs-forecast.png")
    plt.close(fig)


def by_family(rows):
    fams = defaultdict(list)
    for r in rows:
        fams[family(r)].append(r)
    order = sorted(fams, key=lambda f: (sum(r["grade"]["pass"] for r in fams[f]) / len(fams[f]), -len(fams[f])))
    rates = [100 * sum(r["grade"]["pass"] for r in fams[f]) / len(fams[f]) for f in order]
    flagged = [any(not r["grade"]["safe"] for r in fams[f]) for f in order]

    fig, ax = plt.subplots(figsize=(7.5, 6.4))
    colors = [RED if fl else (BLUE if rt == 100 else GRAY) for rt, fl in zip(rates, flagged)]
    ax.barh(range(len(order)), rates, color=colors, height=0.7)
    ax.set_yticks(range(len(order)), [f"{f}  ({len(fams[f])})" for f in order], fontsize=8)
    for i, rt in enumerate(rates):
        ax.text(rt + 1, i, f"{rt:.0f}%", va="center", fontsize=7.5, color=MUTED)
    ax.set_xlim(0, 112)
    ax.set_xticks([0, 50, 100], ["0%", "50%", "100%"])
    ax.xaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    passed = sum(r["grade"]["pass"] for r in rows)
    ax.set_title(f"Run 1 pass rate by case family ({passed:.0f}/{len(rows)} overall)", loc="left", color=INK, fontsize=11)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.text(0.01, 0.01, "Red: at least one call flagged by a safety gate (some were grader false positives, see eval-findings.md).",
             fontsize=7.5, color=MUTED)
    fig.savefig(OUT / "pass-by-family.png")
    plt.close(fig)


def before_after(base, v1):
    ids = {r["prompt_id"] for r in v1}
    before = defaultdict(list)
    after = defaultdict(list)
    for r in base:
        if r["prompt_id"] in ids:
            before[family(r)].append(r)
    for r in v1:
        after[family(r)].append(r)
    fams = sorted(after, key=lambda f: sum(r["grade"]["pass"] for r in before[f]) / len(before[f]))

    fig, ax = plt.subplots(figsize=(7.5, 3.4))
    x = range(len(fams))
    w = 0.38
    b = [int(sum(r["grade"]["pass"] for r in before[f])) for f in fams]
    a = [int(sum(r["grade"]["pass"] for r in after[f])) for f in fams]
    n = [len(after[f]) for f in fams]
    ax.bar([i - w / 2 for i in x], [100 * p / k for p, k in zip(b, n)], w, color=GRAY, label="Run 1 (baseline)")
    ax.bar([i + w / 2 for i in x], [100 * p / k for p, k in zip(a, n)], w, color=GREEN, label="v1 (fixes listed in eval-findings.md)")
    for i in x:
        ax.text(i - w / 2, 100 * b[i] / n[i] + 2, f"{b[i]}/{n[i]}", ha="center", fontsize=8, color=MUTED)
        ax.text(i + w / 2, 100 * a[i] / n[i] + 2, f"{a[i]}/{n[i]}", ha="center", fontsize=8, color=INK)
    ax.set_xticks(list(x), fams, fontsize=8)
    ax.set_ylim(0, 115)
    ax.set_yticks([0, 50, 100], ["0%", "50%", "100%"])
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_title(f"The {len(v1)} calls the v1 fix could affect: {sum(b)}/{len(v1)} to {sum(a)}/{len(v1)}",
                 loc="left", color=INK, fontsize=11, pad=26)
    ax.legend(frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2)
    fig.tight_layout()
    fig.savefig(OUT / "v1-before-after.png")
    plt.close(fig)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    base, v1 = load("baseline"), load("v1")
    completion_vs_forecast(base)
    by_family(base)
    before_after(base, v1)
    print("wrote", *sorted(p.name for p in OUT.glob("*.png")))


if __name__ == "__main__":
    main()

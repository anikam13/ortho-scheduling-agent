"""Containment forecast: daily volume x eligible share x completion rate.

Reads data/clinic.json and data/forecast_assumptions.json and writes docs/forecast.md.
Usage: python3 scripts/forecast.py
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
clinic = json.loads((ROOT / "data" / "clinic.json").read_text())
assumptions = json.loads((ROOT / "data" / "forecast_assumptions.json").read_text())

volumes = clinic["daily_calls"]
types = assumptions["call_types"]
total_calls = sum(volumes.values())


def contained(completion_shift: float = 0.0, drop: str | None = None) -> float:
    total = 0.0
    for name, a in types.items():
        if a["scope"] == "out" or name == drop:
            continue
        completion = max(0.0, min(1.0, a["completion"] + completion_shift))
        total += volumes[name] * a["eligible"] * completion
    return total


rows = []
for name, a in types.items():
    if a["scope"] == "out":
        continue
    c = volumes[name] * a["eligible"] * a["completion"]
    rows.append(f"| {name} | {a['scope']} | {volumes[name]} | {a['eligible']:.0%} | {a['completion']:.0%} | {c:.1f} |")

base = contained()
lines = [
    f"# Containment forecast (assumptions v{assumptions['version']})",
    "",
    f"{assumptions['containment_definition']}",
    "",
    "| Call type | Scope | Calls/day | Eligible | Completion | Contained/day |",
    "|---|---|---:|---:|---:|---:|",
    *rows,
    "",
    f"**Forecast: {base:.1f} of {total_calls} calls/day = {base / total_calls:.1%} containment.**",
    "",
    "## Sensitivity",
    "",
    f"- Every completion rate 5 points lower: {contained(-0.05) / total_calls:.1%}",
    f"- Every completion rate 5 points higher: {contained(0.05) / total_calls:.1%}",
    f"- Without new-patient booking: {contained(drop='new_patient') / total_calls:.1%}",
    "",
    "Out of scope in v1 (transfer with a handoff note): "
    + ", ".join(f"{n} ({volumes[n]})" for n, a in types.items() if a["scope"] == "out")
    + ".",
    "",
]
(ROOT / "docs" / "forecast.md").write_text("\n".join(lines))
print("\n".join(lines))

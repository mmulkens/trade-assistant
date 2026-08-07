# ---------------------------------------------------------------------------
# registry.py — the append-only log of every strategy family we have tested
#
# WHY THIS EXISTS.  A p-value is only honest if you count the shots you have
# taken.  We have already run VCP, momentum, blended-rank momentum and the
# Marubozu pattern past this project; at alpha = 0.05, four attempts carry a ~19%
# chance of at least one false positive, and that number only grows.
#
# So every run is logged, and every verdict is printed alongside the number of
# families tried before it.  This is not bookkeeping for its own sake — it is the
# input to deciding how strict alpha has to be.
#
# The hard rule it supports: FAILING STEP 2 KILLS THE FAMILY.  No tweaking and
# retesting.  Retesting after seeing the outcome is precisely the selection bias
# the framework was built to measure, and it does not show up in the p-value.
# ---------------------------------------------------------------------------

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "registry.jsonl")


def record(strategy_name: str, dataset: str, results, config: dict) -> None:
    """Append one completed study. Never rewrites or deletes prior entries."""
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "strategy": strategy_name,
        "dataset": dataset,
        "config": config,
        "steps": [{"name": r.name, "passed": r.passed, "stat": r.stat,
                   "p_value": r.p_value} for r in results],
    }
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def load() -> list[dict]:
    if not os.path.exists(LOG):
        return []
    with open(LOG, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def families_tested(exclude: str | None = None) -> int:
    """Distinct strategy families logged, optionally ignoring one name.

    Calibration runs are excluded from the count — they are tests OF the
    framework, not searches for edge, so they carry no selection bias.
    """
    from .strategies import CALIBRATION
    names = {e["strategy"] for e in load()} - set(CALIBRATION)
    if exclude:
        names.discard(exclude)
    return len(names)


def summary() -> str:
    """Human-readable listing of every logged study, oldest first."""
    entries = load()
    if not entries:
        return "registry empty — no studies logged yet"

    lines = [f"{len(entries)} stud{'y' if len(entries) == 1 else 'ies'} logged:"]
    for e in entries:
        parts = []
        for s in e["steps"]:
            step_no = s["name"].split(".")[0]
            p = s["p_value"]
            parts.append(f"{step_no}:{'—' if p is None else f'{p:.3f}'}")
        lines.append(f"  {e['ts'][:10]}  {e['strategy']:<12} {e['dataset']:<10} "
                     + "  ".join(parts))
    return "\n".join(lines)

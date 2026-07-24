# ---------------------------------------------------------------------------
# sweep.py — in-process parameter sweep for the walk-forward simulator
#
# A gate-threshold sweep reruns the full simulator per variant, and the expensive
# setup — loading every ticker's price parquet (walker) and computing all
# indicators (prepare) — is threshold-INDEPENDENT, so repeating it per variant is
# pure waste.  run_sweep() builds those shared resources ONCE (build_shared) and
# reuses them across every variant via run(shared=...); only the threshold-
# dependent work (signal index + the portfolio day loop) reruns.
#
# Measured: ~2x faster than N separate runs, and produces byte-identical results
# to running each variant standalone (validated against the terminal-range sweep).
#
# Constraint: variants may vary only gate THRESHOLDS, not indicator windows — the
# shared prepared_data is built with one indicator param set.  run() raises if a
# variant's indicator signature differs, so a window change fails loudly rather
# than silently reusing wrong indicators.
# ---------------------------------------------------------------------------

from __future__ import annotations

import copy
from logging import Logger

from .runner import WalkForwardRunner
from .summary import calculate_summary


def _set_nested(cfg: dict, dotted: str, value) -> None:
    """Set cfg[a][b][c] = value for a dotted path 'a.b.c'."""
    keys = dotted.split(".")
    node = cfg
    for k in keys[:-1]:
        node = node[k]
    node[keys[-1]] = value


def run_sweep(
    config: dict,
    logger: Logger,
    tickers: list[str],
    variants: list[tuple[str, dict]],
) -> list[dict]:
    """Run a gate-threshold sweep, reusing shared indicator prep across variants.

    Parameters
        config   — base config dict.
        tickers  — simulation universe.
        variants — list of (label, overrides); overrides is {dotted.path: value},
                   applied to a deep copy of `config`.  Vary only gate thresholds.

    Returns a list of {label, overrides, run_id, summary} in variant order.
    Each variant writes a normal run to wf_sim.db (fresh run_id, cleared RL state).
    """
    shared = WalkForwardRunner(copy.deepcopy(config), logger).build_shared(tickers)

    results: list[dict] = []
    for label, overrides in variants:
        cfg = copy.deepcopy(config)
        for path, val in overrides.items():
            _set_nested(cfg, path, val)
        run_id = WalkForwardRunner(cfg, logger).run(tickers, shared=shared)
        summary = calculate_summary(cfg["walk_forward"]["wf_db_path"], run_id)
        results.append({"label": label, "overrides": overrides,
                        "run_id": run_id, "summary": summary})
        logger.info({"event": "sweep_variant_done", "label": str(label), "run_id": run_id})
    return results

# ---------------------------------------------------------------------------
# results.py — persisting what a study actually produced
#
# The verdict table is a summary; the grids behind it are the evidence.  Keeping
# them means a finished study can be re-examined without re-running it, and — more
# usefully — that the step-2 null can be inspected PER CONFIGURATION rather than
# only at its maximum.
#
# Layout, one directory per run:
#
#   stats_framework/results/<strategy>/<YYYY-MM-DD_HHMM>/
#       meta.json            strategy settings, universe, window, timings
#       step1_grid.csv       every configuration's in-sample score  (small)
#       step2_null.csv       one row per permutation: its best score and params
#       step2_grid.parquet   full (permutation x configuration) score matrix
#
# A NOTE ON THE FULL MATRIX.  It permits a per-configuration p-value — for each
# cell, the share of permutations whose score at that same cell beat the real one.
# That maps WHERE in the grid (if anywhere) real data beats noise, which the
# max-based headline test cannot show.  It is a diagnostic, not a second test:
# 3510 simultaneous p-values carry an enormous multiple-testing burden, so a
# handful below 0.05 is expected under the null and proves nothing on its own.
# ---------------------------------------------------------------------------

from __future__ import annotations

import json
import os
from datetime import datetime

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.join(HERE, "results")


def new_run(strategy_name: str) -> str:
    """Create and return a fresh timestamped run directory."""
    path = os.path.join(ROOT_DIR, strategy_name,
                        datetime.now().strftime("%Y-%m-%d_%H%M"))
    os.makedirs(path, exist_ok=True)
    return path


def save_meta(path: str, meta: dict) -> None:
    with open(os.path.join(path, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, default=str)


def save_step1(path: str, collected: list) -> pd.DataFrame:
    """collected = [(params, score, n_trades), ...] in grid order."""
    df = pd.DataFrame([{**p, "score": s, "trades": n} for p, s, n in collected])
    df.to_csv(os.path.join(path, "step1_grid.csv"), index=False)
    return df


def save_step2(path: str, params_order: list[dict], scores: np.ndarray,
               trades: np.ndarray, best_rows: list[dict]) -> None:
    """Persist the permutation null.

    params_order — the configuration order used by every row of `scores`
    scores       — (n_perm x n_config) float matrix
    best_rows    — per-permutation winner, for quick inspection
    """
    pd.DataFrame(best_rows).to_csv(os.path.join(path, "step2_null.csv"), index=False)

    cfg = pd.DataFrame(params_order)
    cfg.insert(0, "config_id", np.arange(len(cfg)))
    n_perm, n_cfg = scores.shape
    long = pd.DataFrame({
        "perm": np.repeat(np.arange(n_perm), n_cfg),
        "config_id": np.tile(np.arange(n_cfg), n_perm),
        "score": scores.ravel().astype("float32"),
        "trades": trades.ravel().astype("int32"),
    })
    long.to_parquet(os.path.join(path, "step2_grid.parquet"), index=False)
    cfg.to_csv(os.path.join(path, "step2_configs.csv"), index=False)


def per_config_pvalues(path: str, step1: pd.DataFrame) -> pd.DataFrame:
    """Diagnostic: for each configuration, the share of permutations that beat it.

    See the module note — this is a map, not a test.  Adjacent configurations are
    near-identical, so the cells are heavily correlated and there is no clean
    "expected by chance" count to compare against; read the SHAPE of the map (does
    the excess move systematically with a parameter?), not the tally.
    """
    long = pd.read_parquet(os.path.join(path, "step2_grid.parquet"))
    cfg = pd.read_csv(os.path.join(path, "step2_configs.csv"))
    n_perm = long["perm"].nunique()

    real = step1.copy()
    key = [c for c in cfg.columns if c != "config_id"]
    real = real.merge(cfg, on=key, how="right")

    # Disqualified scores are stored as NaN (min_trades not met).  A NaN on either
    # side must not silently become "the real score wins": a NaN real score has no
    # p-value at all, and NaN permutations are absent draws, not losing ones — so
    # they leave the denominator rather than padding it.
    m = long.merge(real[["config_id", "score"]].rename(columns={"score": "real"}),
                   on="config_id")
    m = m[np.isfinite(m["score"]) & np.isfinite(m["real"])]
    beat = m.assign(win=lambda d: d["score"] >= d["real"]).groupby("config_id")["win"].sum()
    draws = m.groupby("config_id")["score"].size()

    out = cfg.copy()
    rs = real.set_index("config_id")["score"].reindex(out["config_id"]).to_numpy()
    out["real_score"] = rs
    out["null_draws"] = draws.reindex(out["config_id"]).fillna(0).to_numpy().astype(int)
    b = beat.reindex(out["config_id"]).fillna(0).to_numpy()
    with np.errstate(invalid="ignore"):
        out["p"] = np.where(np.isfinite(rs) & (out["null_draws"] > 0),
                            (1 + b) / (1 + out["null_draws"]), np.nan)
    out.to_csv(os.path.join(path, "step2_per_config_p.csv"), index=False)
    return out

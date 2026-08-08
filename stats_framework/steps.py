# ---------------------------------------------------------------------------
# steps.py — the four-step development process
#
#   1. in-sample excellence         a cheap sieve; no statistical claim
#   2. in-sample permutation test   measures DATA-MINING BIAS  <- the decisive one
#   3. walk-forward                 measures PARAMETER STABILITY over time
#   4. walk-forward permutation     measures LUCK in the walk-forward itself
#
# The steps are gates, not a menu: fail one and the strategy family is dead.
# Re-testing after seeing a result is precisely the bias this file exists to
# measure — see registry.py.
#
# THE RULE THAT MAKES STEP 2 VALID.  Each permutation re-runs the ENTIRE
# optimisation and takes ITS best score.  We are not asking "is config #237 good",
# we are asking "is it remarkable that a search over N configs turned up something
# this good".  A search over N configs finds a flattering winner on pure noise too;
# only by repeating the whole search inside the synthetic world do we learn how
# flattering.  Optimising once and permuting the winner tests something else
# entirely and gives a wildly optimistic p-value.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .metrics import concentration
from .metrics import score as score_of
from .metrics import summarise
from .permute import permute
from .spec import Strategy


@dataclass
class OptResult:
    params: dict
    score: float
    detail: dict = field(default_factory=dict)


@dataclass
class StepResult:
    name: str
    passed: bool | None            # None = no pass/fail semantics (steps 1 and 3)
    stat: float
    p_value: float | None = None
    detail: dict = field(default_factory=dict)


def _slice(data, lo: int, hi: int):
    """Row-slice a frame or a panel, keeping the container type."""
    if isinstance(data, pd.DataFrame):
        return data.iloc[lo:hi]
    if isinstance(data, dict):
        return {k: v.iloc[lo:hi] for k, v in data.items()}
    return [v.iloc[lo:hi] for v in data]


def _length(data) -> int:
    return len(data if isinstance(data, pd.DataFrame) else
               (next(iter(data.values())) if isinstance(data, dict) else data[0]))


# ---------------------------------------------------------------------------
# Optimisation — the atom every step is built from
# ---------------------------------------------------------------------------

def optimize(strategy: Strategy, data, collect: list | None = None) -> OptResult:
    """Run the full grid and return the best-scoring configuration.

    Ties are broken by first-seen, and the enumeration order is deterministic, so
    the same data always yields the same winner — important for reproducibility
    across the thousands of runs a permutation test performs, and it lets callers
    compare configuration k across permutations by position.

    `collect`, when given, receives (params, score, n_trades) for EVERY
    configuration — the evidence behind the headline number.
    """
    # Derived from the window actually being optimised, so the floor means the same
    # thing on a full in-sample slice and on a short walk-forward train window.
    floor = strategy.trade_floor(_length(data))
    best = OptResult(params={}, score=float("-inf"))
    fast = strategy.simulate_grid(data)
    pairs = fast if fast is not None else (
        (params, strategy.simulate(data, **params)) for params in strategy.grid())
    for params, res in pairs:
        s = score_of(res, floor, strategy.objective)
        if collect is not None:
            collect.append((dict(params), s, res.n_trades))
        if s > best.score:
            best = OptResult(params=dict(params), score=s, detail=summarise(res))
    return best


# ---------------------------------------------------------------------------
# Step 1 — in-sample excellence
# ---------------------------------------------------------------------------

# Sieve floors, per objective.  Deliberately low: step 1 exists only to stop us
# spending permutations on something hopeless, and a high bar here would quietly
# become a second selection filter.
FLOOR = {"pf": 1.0, "sharpe": 0.3}


def step1_in_sample(strategy: Strategy, data, threshold: float | None = None,
                    collect: list | None = None) -> StepResult:
    """Optimise on the in-sample data and check the winner clears a floor.

    This proves nothing — it is a sieve.  A strategy that cannot look good even
    WITH the benefit of optimisation on data it has already seen is not worth
    spending permutations on.
    """
    if threshold is None:
        threshold = FLOOR[strategy.objective]
    best = optimize(strategy, data, collect=collect)
    ok = np.isfinite(best.score) and best.score >= threshold

    # Re-run the winner to recover its trade positions, then measure how bunched in
    # time they are.  A high concentration means the headline number rests on a
    # handful of months, whatever the trade count says.
    conc = {}
    if best.params:
        res = strategy.simulate(data, **best.params)
        cal = (data if isinstance(data, pd.DataFrame) else
               (next(iter(data.values())) if isinstance(data, dict) else data[0])).index
        conc = concentration(getattr(res, "bar_index", None), cal)

    return StepResult("1. in-sample excellence", ok, best.score,
                      detail={"params": best.params, **best.detail,
                              "threshold": threshold, **conc})


# ---------------------------------------------------------------------------
# Step 2 — in-sample permutation test
# ---------------------------------------------------------------------------

def step2_is_mcpt(strategy: Strategy, data, n_perm: int = 200, seed: int = 0,
                  mode: str = "component", alpha: float = 0.05,
                  progress=None, sink: dict | None = None) -> StepResult:
    """Monte Carlo permutation test of the whole optimisation.

    Permutation starts at strategy.warmup so indicators initialise on real history.
    """
    real = optimize(strategy, data)
    rng = np.random.default_rng(seed)

    null = np.empty(n_perm)
    diag_trades = np.empty(n_perm)
    # `sink` captures the whole (permutation x configuration) surface, not just its
    # maxima, so the null can afterwards be inspected per configuration.
    grid_scores, grid_trades, best_rows, order = [], [], [], None
    for k in range(n_perm):
        synthetic = permute(data, start=strategy.warmup, seed=rng, mode=mode)
        per_cfg = [] if sink is not None else None
        best = optimize(strategy, synthetic, collect=per_cfg)
        null[k] = best.score
        diag_trades[k] = best.detail.get("trades", np.nan)
        if sink is not None:
            if order is None:
                order = [p for p, _, _ in per_cfg]
            grid_scores.append([s for _, s, _ in per_cfg])
            grid_trades.append([n for _, _, n in per_cfg])
            best_rows.append({"perm": k, "score": best.score,
                              "trades": best.detail.get("trades"), **best.params})
        if progress:
            progress(k + 1, n_perm)

    if sink is not None:
        # -inf marks disqualified configs; store as NaN so the parquet stays numeric.
        sc = np.array(grid_scores, dtype=float)
        sc[~np.isfinite(sc)] = np.nan
        sink.update(order=order, scores=sc,
                    trades=np.array(grid_trades, dtype=np.int64), best=best_rows)

    finite = null[np.isfinite(null)]
    # The +1s make the p-value valid rather than merely descriptive: with a finite
    # number of permutations, p can never honestly be 0.
    p = (1 + int((finite >= real.score).sum())) / (1 + len(finite))
    return StepResult("2. in-sample permutation", p <= alpha, real.score, p,
                      detail={"params": real.params, **real.detail,
                              "null_mean": float(finite.mean()) if finite.size else np.nan,
                              "null_max": float(finite.max()) if finite.size else np.nan,
                              "n_perm": len(finite), "alpha": alpha,
                              # Trade-count drift between real and synthetic worlds is
                              # the diagnostic for the volatility-clustering caveat:
                              # stops behave differently when vol stops clustering.
                              "real_trades": real.detail.get("trades"),
                              "null_trades": float(np.nanmean(diag_trades))})


# ---------------------------------------------------------------------------
# Step 3 — walk-forward
# ---------------------------------------------------------------------------

def walk_forward(strategy: Strategy, data, train: int, step: int):
    """Roll a train/trade window forward, returning the stitched OOS return stream.

    Each fold optimises on [anchor, anchor+train) and trades [anchor+train,
    anchor+train+step).  Every fold's simulate() call receives the warmup bars
    that precede its window, so indicators are never cold; only the returns
    belonging to the out-of-sample slice are kept.
    """
    n = _length(data)
    w = strategy.warmup
    oos, chosen, trades = [], [], 0
    anchor = 0
    while anchor + train + step <= n:
        tr = _slice(data, anchor, anchor + train)
        best = optimize(strategy, tr)
        if not np.isfinite(best.score):
            anchor += step
            continue
        # Test slice carries `w` bars of lead-in; those returns are then dropped.
        te = _slice(data, anchor + train - w, anchor + train + step)
        res = strategy.simulate(te, **best.params)
        r = np.asarray(res.returns, dtype=float)
        oos.append(r[w:] if len(r) > w else r)
        chosen.append(best.params)
        trades += res.n_trades
        anchor += step
    stitched = np.concatenate(oos) if oos else np.zeros(0)
    return stitched, chosen, trades


def step3_walk_forward(strategy: Strategy, data, train: int, step: int) -> StepResult:
    from .metrics import OBJECTIVES
    rets, chosen, trades = walk_forward(strategy, data, train, step)
    pf = OBJECTIVES[strategy.objective](rets)
    # How often the optimiser changed its mind — a proxy for parameter stability.
    flips = sum(1 for a, b in zip(chosen, chosen[1:]) if a != b)
    return StepResult("3. walk-forward", None, pf,
                      detail={"folds": len(chosen), "param_changes": flips,
                              "trades": trades, "chosen": chosen})


# ---------------------------------------------------------------------------
# Step 4 — walk-forward permutation test
# ---------------------------------------------------------------------------

def step4_wf_mcpt(strategy: Strategy, data, train: int, step: int,
                  n_perm: int = 200, seed: int = 0, mode: str = "component",
                  alpha: float = 0.05, progress=None) -> StepResult:
    """The whole walk-forward — every re-optimisation included — repeated on
    permuted data.

    The first training block stays REAL and only the out-of-sample region is
    permuted.  In the real run that first optimisation also saw genuine data, so
    permuting it would compare two different procedures.
    """
    from .metrics import OBJECTIVES
    obj = OBJECTIVES[strategy.objective]

    real_rets, _, _ = walk_forward(strategy, data, train, step)
    real_pf = obj(real_rets)

    rng = np.random.default_rng(seed)
    null = np.empty(n_perm)
    for k in range(n_perm):
        synthetic = permute(data, start=strategy.warmup + train, seed=rng, mode=mode)
        r, _, _ = walk_forward(strategy, synthetic, train, step)
        null[k] = obj(r)
        if progress:
            progress(k + 1, n_perm)

    finite = null[np.isfinite(null)]
    p = (1 + int((finite >= real_pf).sum())) / (1 + len(finite))
    return StepResult("4. walk-forward permutation", p <= alpha, real_pf, p,
                      detail={"null_mean": float(finite.mean()) if finite.size else np.nan,
                              "n_perm": len(finite), "alpha": alpha})

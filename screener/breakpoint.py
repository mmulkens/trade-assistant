# ---------------------------------------------------------------------------
# breakpoint.py — Two-segment piecewise-linear base detector (robust)
#
# Responsibilities:
#   - Fit a robust (Theil–Sen) straight line to a run of log prices.
#   - Search a window for the single breakpoint (knot) that splits it into a
#     steep advancing left leg and a near-flat quiet right leg — the base.
#   - Report the located base's geometry (start, length) and the quality of
#     both legs (slope and R²), plus a jitter measure for stability.
#
# Why robust regression (Theil–Sen), not OLS:
#   A single gap or spike in a ~200-day window can dominate an ordinary
#   least-squares slope and even flip its sign.  Theil–Sen takes the MEDIAN of
#   all pairwise slopes, so an outlier moves at most a handful of the O(n²)
#   pairs and cannot swing the estimate.  Implemented in pure numpy — no scipy —
#   to match the dependency-free convention of utils/pm_math and
#   signal_engine/indicators.
#
# Why log price:
#   Fitting log(close) makes the left-leg slope a per-day fractional growth rate
#   (≈ %/day once small), directly comparable across names and price levels.  A
#   €10 stock rising 2%/day and a €400 stock rising 2%/day get the same slope.
#
# Why this lives in a once-daily screener and not the WF hot loop:
#   The search is O(candidate-knots) Theil–Sen fits per name; affordable once a
#   day over a post-gate survivor set, never inside a per-day simulation loop.
#
# Design rules:
#   - Pure functions on numpy arrays: no pandas, no I/O, no logging.
#   - "Locate" and "judge quality" are kept separate: the optimizer LOCATES the
#     base (argmax left slope subject to a flat right leg); the R² values it
#     reports are for the orchestrator's quality gates, not baked into the search
#     (hard-gates-over-scores principle).
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def theil_sen(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Robust line fit: median of all pairwise slopes, then median intercept.

        slope     = median_{i<j} (y_j − y_i) / (x_j − x_i)
        intercept = median_i (y_i − slope · x_i)

    Returns (slope, intercept).  Requires at least two points with distinct x;
    returns (nan, nan) otherwise.  Pairs with equal x are skipped (their slope
    would be ±inf).  O(n²) in the number of points — fine for the ≤~200-bar
    windows used here, computed with a single broadcast rather than a Python
    double loop.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    n = x.size
    if n < 2:
        return float("nan"), float("nan")

    # Upper-triangular (i<j) pairwise differences via broadcasting.
    iu, ju = np.triu_indices(n, k=1)
    dx = x[ju] - x[iu]
    dy = y[ju] - y[iu]
    good = dx != 0.0
    if not np.any(good):
        return float("nan"), float("nan")

    slope = float(np.median(dy[good] / dx[good]))
    intercept = float(np.median(y - slope * x))
    return slope, intercept


def _ss_res(y: np.ndarray, slope: float, intercept: float) -> float:
    """Residual sum of squares of the fitted line against `y`.

    The quantity the breakpoint search minimises (summed over both legs): the
    knot that best explains the window as "one line then another" is the one
    with the smallest total residual.  Returns +inf for an unusable fit so it is
    never selected.
    """
    y = np.asarray(y, dtype=float)
    if y.size < 2 or np.isnan(slope):
        return float("inf")
    x = np.arange(y.size, dtype=float)
    pred = intercept + slope * x
    return float(np.sum((y - pred) ** 2))


def _r2(y: np.ndarray, slope: float, intercept: float) -> float:
    """Coefficient of determination of the fitted line against `y`.

        R² = 1 − SS_res / SS_tot

    Measures how much of the leg's variation the straight line explains: a steep
    left leg with a low R² is a ragged move, not a clean trend.  (A quiet base is
    mostly noise around a near-constant, so its SS_tot is tiny and its R² is
    naturally low or negative — right_r2 is therefore reported for inspection but
    is a poor gate on the base leg; the flat-slope constraint and the SSE-based
    knot selection are what qualify the base.)  Returns nan when the leg is
    constant (SS_tot = 0).  R² can go negative for a bad fit; left as-is so a
    gate sees how bad.
    """
    y = np.asarray(y, dtype=float)
    if y.size < 2 or np.isnan(slope):
        return float("nan")
    x = np.arange(y.size, dtype=float)
    pred = intercept + slope * x
    ss_res = float(np.sum((y - pred) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    if ss_tot == 0.0:
        return float("nan")
    return 1.0 - ss_res / ss_tot


@dataclass
class BreakpointResult:
    """Outcome of a breakpoint search over one window of log prices.

    Geometry is reported in two frames so callers can use whichever is natural:
      - `base_length`: bars from the knot to the window end (the quiet right leg).
      - `base_start_offset`: bars back from the window end to the knot — i.e.
        `base_length` (kept as a named alias; the base starts where the right
        leg starts).  The absolute calendar date is resolved by the orchestrator,
        which holds the DatetimeIndex.

    `found` is True only when a knot satisfied the flat-right-leg constraint.
    When False the remaining fields describe the best-effort flattest-right knot
    for diagnostics, and the orchestrator treats the name as failing Step 4.
    """
    found: bool
    base_length: int            # bars in the right (base) leg
    base_start_offset: int      # bars back from window end to the knot (== base_length)
    left_slope: float           # log-price slope of the advancing left leg (%/day ≈ slope·100)
    right_slope: float          # log-price slope of the quiet right leg (≈ 0 for a flat base)
    left_r2: float
    right_r2: float
    n_window: int               # number of bars actually in the searched window


def optimize_breakpoint(
    log_prices: np.ndarray,
    *,
    min_base: int = 30,
    max_base: int = 170,
    min_left: int = 20,
    flat_right_max: float = 0.0015,
    min_left_r2: float = 0.0,
) -> BreakpointResult:
    """Locate the base: a steep advancing left leg resolving into a flat base.

    Walks every candidate knot whose right leg (the base) is between `min_base`
    and `max_base` bars long and whose left leg has at least `min_left` bars,
    Theil–Sen-fitting both legs on the log prices.  A knot is ELIGIBLE when:
      - the right-leg slope is flat:        |right_slope| ≤ flat_right_max
      - the left leg genuinely advanced:    left_slope > 0
      - (optional) the left leg fits well:  left_r2 ≥ min_left_r2  (0 = off)
    Among eligible knots it selects the one that MINIMISES the two-segment
    residual SSE (left SS_res + right SS_res) — the classic single-breakpoint
    least-squares criterion, which pins the knot at the true regime change.

    Why min-SSE rather than a literal "maximise left slope":
        For a clean prior advance the left-leg slope is nearly the same wherever
        the knot sits inside the advance, so maximising it is degenerate and
        noise-decides the knot.  Worse, Theil–Sen's robustness lets a base that
        swallows the tail of the advance still read as flat (the flat majority
        dominates the median slope).  Minimising total residual breaks both
        problems: a base that eats advancing bars carries a large right-leg
        residual, so the true knot wins.  The design's "steep left, flat right"
        shape is exactly what this criterion selects for a VCP — the flat-right
        constraint and the left_slope>0 requirement keep the intent, while the
        SSE objective does the pinning the raw slope-max cannot.

    Maximising fit while requiring left_slope>0 still folds the prior-uptrend
    prerequisite in: a name with no advance before the base has no eligible knot.

    Parameters are offsets within the supplied window; the window itself (its
    length and end date) is chosen by the caller.  `log_prices[-1]` is the most
    recent (as-of) bar.

    Returns a BreakpointResult.  `found=False` when no eligible knot exists —
    the window is too short, there was no prior advance, or nothing in it looks
    like a quiet base; the orchestrator then rejects the name at Step 4.  Even
    then the flattest-right candidate's geometry is returned for diagnostics.
    """
    y = np.asarray(log_prices, dtype=float)
    w = y.size

    empty = BreakpointResult(
        found=False, base_length=0, base_start_offset=0,
        left_slope=float("nan"), right_slope=float("nan"),
        left_r2=float("nan"), right_r2=float("nan"), n_window=w,
    )

    # Knot index k is the last bar of the left leg / first bar of the right leg.
    # Right (base) leg = y[k:] has length w-k; require min_base ≤ w-k ≤ max_base.
    # Left leg = y[:k+1] (inclusive of k) has length k+1; require ≥ min_left.
    # k_hi gives the shortest allowed base (min_base); k_lo the longest (max_base).
    k_lo = max(min_left - 1, w - 1 - max_base)
    k_hi = w - 1 - min_base
    if w < min_left + min_base or k_lo > k_hi:
        return empty

    best: BreakpointResult | None = None             # eligible knot with the smallest total SSE
    best_sse = float("inf")
    flattest: BreakpointResult | None = None          # fallback: smallest |right slope|
    flattest_abs = float("inf")

    for k in range(k_lo, k_hi + 1):
        left = y[: k + 1]
        right = y[k:]

        ls, li = theil_sen(np.arange(left.size, dtype=float), left)
        rs, ri = theil_sen(np.arange(right.size, dtype=float), right)
        if np.isnan(ls) or np.isnan(rs):
            continue

        left_r2 = _r2(left, ls, li)
        cand = BreakpointResult(
            found=True,
            base_length=right.size,
            base_start_offset=right.size,
            left_slope=ls,
            right_slope=rs,
            left_r2=left_r2,
            right_r2=_r2(right, rs, ri),
            n_window=w,
        )

        # Track the flattest right leg regardless of other constraints, so a
        # not-found result still carries a sensible base_* for diagnostics.
        if abs(rs) < flattest_abs:
            flattest_abs = abs(rs)
            flattest = cand

        # Eligibility: flat right leg, a real prior advance, optional left fit.
        if abs(rs) > flat_right_max:
            continue
        if ls <= 0:
            continue
        if min_left_r2 > 0.0 and (np.isnan(left_r2) or left_r2 < min_left_r2):
            continue

        total_sse = _ss_res(left, ls, li) + _ss_res(right, rs, ri)
        if total_sse < best_sse:
            best_sse = total_sse
            best = cand

    if best is not None:
        return best
    if flattest is not None:
        # No eligible knot: report the flattest candidate but mark it not-found
        # so Step 4 rejects the name.
        flattest.found = False
        return flattest
    return empty

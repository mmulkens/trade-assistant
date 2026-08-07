# ---------------------------------------------------------------------------
# metrics.py — scoring a return stream
#
# Profit factor is the optimisation objective (agreed 2026-08).  It needs no
# risk-free rate, is scale-free, and handles a stream that is mostly zeros (a
# strategy sitting in cash) without distortion — flat bars contribute to neither
# gross profit nor gross loss.
#
# RISK-FREE RATE.  Tier 1 uses rf = 0 throughout.  The permutation test compares
# real against synthetic data under identical treatment, so a constant rf shifts
# both sides equally and only adds noise.  Where rf genuinely matters is comparing
# a partly-in-cash strategy against buy-and-hold — Strategy C sat ~60% in cash,
# and at the 2023-24 EUR deposit rate of 4% that is ~2.4%/yr of real yield.  That
# belongs in Tier 2 (walk_forward/) alongside costs and tax, not here.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np

# Returned instead of +inf when a config never loses.  Keeps the optimiser's
# comparisons total (inf == inf ties are unorderable) while still ranking such a
# config above any realistic one; the min-trade guard is what stops it being a
# 2-trade artefact.
PF_CAP = 1e6


def profit_factor(returns: np.ndarray) -> float:
    """Gross profit / gross loss.  1.0 = break-even, higher is better."""
    r = returns[np.isfinite(returns)]
    if r.size == 0:
        return 0.0
    gain = r[r > 0].sum()
    loss = -r[r < 0].sum()
    if loss <= 0:
        return PF_CAP if gain > 0 else 0.0
    return float(gain / loss)


def sharpe(returns: np.ndarray, periods: int = 252) -> float:
    """Annualised Sharpe with rf = 0 (see module note).  Reporting only."""
    r = returns[np.isfinite(returns)]
    if r.size < 2 or r.std(ddof=1) == 0:
        return 0.0
    return float(r.mean() / r.std(ddof=1) * np.sqrt(periods))


def total_return(returns: np.ndarray) -> float:
    r = returns[np.isfinite(returns)]
    return float(np.prod(1.0 + r) - 1.0) if r.size else 0.0


def max_drawdown(returns: np.ndarray) -> float:
    """Largest peak-to-trough fall of the compounded stream, as a negative number."""
    r = returns[np.isfinite(returns)]
    if r.size == 0:
        return 0.0
    eq = np.cumprod(1.0 + r)
    return float((eq / np.maximum.accumulate(eq) - 1.0).min())


OBJECTIVES = {"pf": profit_factor, "sharpe": sharpe}


def score(result, min_trades: int, objective: str = "pf") -> float:
    """The optimiser's objective, with the min-trade guard applied.

    Disqualified configs return -inf so they can never win a maximisation, in the
    real run or in any permutation.  The guard must be identical on both sides or
    the comparison is rigged.

    CHOOSING THE OBJECTIVE — this is not cosmetic.  Profit factor is invariant to
    scaling the whole return stream, so it is BLIND to any strategy whose edge is
    in sizing rather than direction: volatility management multiplies returns by a
    time-varying factor and PF barely moves.  Measured here on the volscale
    control, PF picked the least-scaled configuration (exposure 0.99, i.e. plain
    buy-and-hold) and produced p = 0.60.
    So: 'pf' for discrete-trade strategies where each trade is a win or a loss,
    'sharpe' for continuous-exposure strategies.  Scores are never compared across
    strategies — only against a strategy's own permutations — so a per-strategy
    objective is safe.
    """
    if result.n_trades < min_trades:
        return float("-inf")
    return OBJECTIVES[objective](result.returns)


def summarise(result) -> dict:
    r = result.returns
    return {"pf": profit_factor(r), "sharpe": sharpe(r), "total": total_return(r),
            "maxdd": max_drawdown(r), "trades": result.n_trades,
            "exposure": result.exposure}

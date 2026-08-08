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
import pandas as pd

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


def concentration(bar_index, calendar) -> dict:
    """How bunched in time are these trades?

    A large trade count is not a large body of evidence if the trades all fall in
    one turbulent stretch: gapfade's best configuration had 1923 trades of which 779
    were in March 2020, and its profit factor collapsed from 3.10 to 1.23 once that
    month was removed. `min_trades` cannot see this; this can.

    Returns the share of trades in the single busiest month and in the busiest five,
    plus an effective sample size — Kish's n_eff = (sum w)^2 / sum(w^2) over monthly
    counts, i.e. how many evenly-filled months the sample is really worth.
    """
    if bar_index is None or len(bar_index) == 0:
        return {}
    months = pd.Series(pd.DatetimeIndex(calendar)[np.asarray(bar_index)]).dt.to_period("M")
    counts = months.value_counts().to_numpy().astype(float)
    total = counts.sum()
    order = np.sort(counts)[::-1]
    return {"top1_share": float(order[0] / total),
            "top5_share": float(order[:5].sum() / total),
            "months": int(len(counts)),
            "n_eff_months": float(total ** 2 / (counts ** 2).sum())}


def summarise(result) -> dict:
    """Report only the statistics the return stream can actually support.

    Two kinds of stream reach this function and they support different things:
      per-BAR  — a time-ordered series; an equity curve, drawdown and annualised
                 Sharpe are all meaningful
      per-TRADE — an unordered collection of overlapping trades across tickers;
                 compounding them is meaningless, so total return, drawdown and
                 annualised Sharpe are withheld and per-trade statistics reported

    Profit factor is order-independent and valid for both.
    """
    r = result.returns
    out = {"pf": profit_factor(r), "trades": result.n_trades,
           "exposure": result.exposure}
    finite = r[np.isfinite(r)]

    if getattr(result, "aggregated", False):
        # Only the ratio survives pre-aggregation; anything else computed from two
        # summed buckets would be a confident-looking wrong number.
        out.update(sharpe=float("nan"), total=float("nan"), maxdd=float("nan"),
                   per_trade=float("nan"), win_rate=float("nan"))
    elif not getattr(result, "sequential", True):
        out.update(sharpe=float("nan"), total=float("nan"), maxdd=float("nan"),
                   per_trade=float(finite.mean()) if finite.size else float("nan"),
                   win_rate=float((finite > 0).mean()) if finite.size else float("nan"))
    else:
        out.update(sharpe=sharpe(r), total=total_return(r), maxdd=max_drawdown(r),
                   per_trade=float("nan"), win_rate=float("nan"))
    return out

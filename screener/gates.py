# ---------------------------------------------------------------------------
# gates.py — Cheap, base-independent hard gates (pipeline Steps 1–3)
#
# These run BEFORE the expensive breakpoint optimisation, cheapest-and-most-
# eliminative first, so the O(candidate-knots) argmax is paid only on names that
# already clear liquidity, trend, relative strength, and (optionally) a loose
# contraction pre-filter.  Everything here is evaluated on the as-of bar
# (prev_date) of a pre-sliced series — no indicator is recomputed and no future
# bar is ever read.
#
# Each gate is a pure function returning a (passed, value) pair or a small
# dataclass, so the orchestrator can both decide and log the underlying number
# for later threshold calibration (this module is a calibration proving ground).
#
# Step ordering (from the design brief §4):
#   Step 1  Liquidity & structural gates  — this file
#   Step 2  Region-aware relative strength — RS metric here; the cross-sectional
#           percentile rank is assembled by the orchestrator (it needs the whole
#           universe at once) and gated there.
#   Step 3  Loose contraction pre-filter   — this file; optional (default off),
#           a pure speed throttle for large survivor sets.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class GateOutcome:
    """Pass/fail of a composite gate plus the raw values behind the decision.

    `reason` is '' on a pass, else a machine-readable code for the first failing
    sub-check (same convention as the signal engine's strategy reason codes).
    `values` carries every computed number regardless of pass/fail, so the
    orchestrator logs a full diagnostic row even for names it rejects.
    """
    passed: bool
    reason: str = ""
    values: dict = field(default_factory=dict)


def _last(series: pd.Series) -> float:
    """Latest value of a pre-sliced series as a float, or nan if empty/NaN."""
    if series is None or len(series) == 0:
        return float("nan")
    v = float(series.iloc[-1])
    return v


def trend_template(
    df: pd.DataFrame,
    sma50: pd.Series,
    sma150: pd.Series,
    sma200: pd.Series,
    *,
    slope_bars: int,
    min_above_low_pct: float,
    max_below_high_pct: float,
    high_low_lookback: int,
) -> GateOutcome:
    """Minervini trend template on the as-of bar (all checks AND-ed).

    The six classic conditions, defined on SIMPLE moving averages:
        1. close > SMA50
        2. SMA50 > SMA150
        3. SMA150 > SMA200
        4. SMA200 rising over ~1 month (SMA200[now] > SMA200[now − slope_bars])
        5. close ≥ (1 + min_above_low_pct/100) × 52-week low
        6. close ≤ 52-week high, and within max_below_high_pct% of it

    The 52-week extremes use `high_low_lookback` bars (≈252) of the high/low.
    Returns the first failing condition as the reason code; the SMA stack and the
    distances are always recorded in `values` for calibration.
    """
    close = float(df["close"].iloc[-1])
    s50, s150, s200 = _last(sma50), _last(sma150), _last(sma200)

    # Rising-SMA200 slope: compare against the reading slope_bars ago.  Needs the
    # SMA defined that far back, which the orchestrator's min_bars guarantees.
    s200_prev = (
        float(sma200.iloc[-1 - slope_bars])
        if sma200 is not None and len(sma200) > slope_bars
        else float("nan")
    )

    lookback = min(high_low_lookback, len(df))
    hi_52w = float(df["high"].iloc[-lookback:].max())
    lo_52w = float(df["low"].iloc[-lookback:].min())

    pct_above_low = (close / lo_52w - 1.0) * 100.0 if lo_52w > 0 else float("nan")
    pct_below_high = (1.0 - close / hi_52w) * 100.0 if hi_52w > 0 else float("nan")

    values = {
        "close": round(close, 4),
        "sma50": round(s50, 4) if not np.isnan(s50) else None,
        "sma150": round(s150, 4) if not np.isnan(s150) else None,
        "sma200": round(s200, 4) if not np.isnan(s200) else None,
        "sma200_slope_bars": slope_bars,
        "pct_above_52w_low": round(pct_above_low, 2) if not np.isnan(pct_above_low) else None,
        "pct_below_52w_high": round(pct_below_high, 2) if not np.isnan(pct_below_high) else None,
    }

    # Any NaN in the stack means insufficient history for a reliable read → fail.
    if any(np.isnan(v) for v in (s50, s150, s200, s200_prev)):
        return GateOutcome(False, "trend:insufficient_sma_history", values)

    if not close > s50:
        return GateOutcome(False, "trend:close_below_sma50", values)
    if not s50 > s150:
        return GateOutcome(False, "trend:sma50_below_sma150", values)
    if not s150 > s200:
        return GateOutcome(False, "trend:sma150_below_sma200", values)
    if not s200 > s200_prev:
        return GateOutcome(False, "trend:sma200_not_rising", values)
    if not np.isnan(pct_above_low) and pct_above_low < min_above_low_pct:
        return GateOutcome(False, "trend:too_close_to_52w_low", values)
    if not np.isnan(pct_below_high) and pct_below_high > max_below_high_pct:
        return GateOutcome(False, "trend:too_far_below_52w_high", values)

    return GateOutcome(True, "", values)


def liquidity(
    dollar_vol_median: pd.Series,
    close: float,
    *,
    fx_to_ref: float | None,
    min_dollar_vol_ref: float,
    min_price: float,
) -> GateOutcome:
    """Liquidity & price floor on the as-of bar.

    The 20-day MEDIAN of close×volume (robust to a single volume spike) is
    converted into the reference currency via the static `fx_to_ref` multiplier
    and compared against `min_dollar_vol_ref` (a floor expressed in that one
    reference currency, so a single threshold spans every market).  When the FX
    rate is unknown (`fx_to_ref` is None) the native figure is compared directly
    and the gap is recorded — a deliberate, logged fallback rather than a guess.

    The price floor is applied in the name's native currency (a per-share price
    is a native-currency concept); set `min_price` ≤ 0 to disable it.
    """
    dv_native = _last(dollar_vol_median)
    rate = 1.0 if fx_to_ref is None else fx_to_ref
    dv_ref = dv_native * rate
    values = {
        "dollar_vol_median_native": round(dv_native, 2) if not np.isnan(dv_native) else None,
        "dollar_vol_median_ref": round(dv_ref, 2) if not np.isnan(dv_ref) else None,
        "fx_to_ref": fx_to_ref,
        "price": round(close, 4),
    }

    if np.isnan(dv_native):
        return GateOutcome(False, "liquidity:no_volume_history", values)
    if min_price > 0 and close < min_price:
        return GateOutcome(False, "liquidity:price_below_floor", values)
    if dv_ref < min_dollar_vol_ref:
        return GateOutcome(False, "liquidity:dollar_volume_too_low", values)
    return GateOutcome(True, "", values)


def rs_blended_return(rs_line: pd.Series, lookbacks: list[int], weights: list[float]) -> float:
    """Blended trailing relative-strength return from the RS line, as of now.

    The RS line is close / benchmark_close (reused from signal_engine.indicators):
    its trailing return over L bars,

        rs_line[-1] / rs_line[-1-L] − 1,

    equals the stock's return over L minus the benchmark's over the same L — i.e.
    pure out/under-performance, benchmark-neutralised.  Several lookbacks are
    blended (IBD-style, recent windows weighted up) into one scalar per name,
    which the orchestrator percentile-ranks CROSS-SECTIONALLY within a home
    market to produce the 1–99 RS rank the Step-2 gate thresholds.

    Returns nan if the RS line is too short for the longest lookback, so that
    name is left unranked (and fails the RS gate) rather than ranked on a guess.
    """
    if rs_line is None or len(rs_line) == 0:
        return float("nan")
    n = len(rs_line)
    now = float(rs_line.iloc[-1])
    if np.isnan(now) or now <= 0:
        return float("nan")

    acc = 0.0
    wsum = 0.0
    for lb, w in zip(lookbacks, weights):
        if n <= lb:
            return float("nan")
        past = float(rs_line.iloc[-1 - lb])
        if np.isnan(past) or past <= 0:
            return float("nan")
        acc += w * (now / past - 1.0)
        wsum += w
    return acc / wsum if wsum > 0 else float("nan")


def contraction_prefilter(
    atr20: pd.Series,
    atr100: pd.Series,
    vol_recent_avg: pd.Series,
    vol_base_avg: pd.Series,
    *,
    atr_ratio_max: float,
    volume_dryup_max: float,
    use_volume: bool,
) -> GateOutcome:
    """Loose Step-3 contraction pre-filter on the RAW as-of window (optional).

    A cheap, scale-free, repaint-free throttle that culls names not contracting
    *at all* before the argmax is paid, NOT a quality judgement of the base
    (that is Steps 4–5 on the located base).  Two orthogonal, deliberately loose
    axes:

      - ATR contraction ratio  ATR20 / ATR100 < atr_ratio_max  (primary).
        Scale-free, so FX-irrelevant; reuses the ATR100 pre-contraction
        normaliser.  Loose because this is a hard gate on the raw window: too
        tight here could cull a name whose base, once located, would pass.

      - Trailing volume dry-up  vol_recent_avg / vol_base_avg < volume_dryup_max
        (optional complement, `use_volume`).  A different axis (volume, not
        volatility); kept permissive — reject only clear distribution.

    Both are loose by construction: cull only on the unambiguous.  Returns the
    ATR ratio and (if used) the volume ratio in `values` for calibration.
    """
    a20, a100 = _last(atr20), _last(atr100)
    atr_ratio = a20 / a100 if (not np.isnan(a20) and not np.isnan(a100) and a100 > 0) else float("nan")
    values = {"atr20_atr100": round(atr_ratio, 4) if not np.isnan(atr_ratio) else None}

    if np.isnan(atr_ratio):
        return GateOutcome(False, "prefilter:no_atr_history", values)
    if atr_ratio >= atr_ratio_max:
        return GateOutcome(False, "prefilter:not_contracting", values)

    if use_volume:
        vr, vb = _last(vol_recent_avg), _last(vol_base_avg)
        vol_ratio = vr / vb if (not np.isnan(vr) and not np.isnan(vb) and vb > 0) else float("nan")
        values["vol_recent_base_ratio"] = round(vol_ratio, 4) if not np.isnan(vol_ratio) else None
        # Permissive: only a clearly elevated recent volume (distribution) fails.
        if not np.isnan(vol_ratio) and vol_ratio >= volume_dryup_max:
            return GateOutcome(False, "prefilter:no_volume_dryup", values)

    return GateOutcome(True, "", values)

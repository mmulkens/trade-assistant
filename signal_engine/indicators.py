# ---------------------------------------------------------------------------
# indicators.py
#
# Pure technical-indicator functions that operate on pandas Series/DataFrames.
# No side effects, no logging, no config access — every function takes data in
# and returns data out. This makes them trivially testable and reusable by
# future components (e.g. Position Manager also needs ATR).
# ---------------------------------------------------------------------------

from typing import Callable

import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average using pandas EWM (span form).

    'adjust=False' uses the recursive definition:
        EMA[t] = alpha * price[t] + (1 - alpha) * EMA[t-1]
    where alpha = 2 / (span + 1).

    This matches the standard trading-platform convention (TradingView, MT5).
    'adjust=True' (the pandas default) uses a weighted sum of all past
    observations, which gives slightly different early values.
    """
    return series.ewm(span=period, adjust=False).mean()


def sma(series: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average — the unweighted rolling mean over `period` bars.

    The EMA above is what the trend-following strategies (A–D) stack; this is
    the complementary unweighted average that the VCP screener's Minervini
    trend template is specified against (price > SMA50 > SMA150 > SMA200, with a
    rising SMA200).  Minervini's template is defined on *simple* moving averages,
    so the screener must not substitute the EMA stack the engine already
    computes — the two answer subtly different questions and the convention here
    is the SMA one.

    The first `period-1` positions are NaN (insufficient history); callers that
    need a rising-slope test must allow for that warm-up on top of `period`.
    Lives here, beside `ema`, so moving-average math stays in the one shared
    module both the engine and the screener import (no parallel re-implementation).
    """
    return series.rolling(period).mean()


def macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal_period: int = 9,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Standard MACD indicator (12/26/9 by default).

    MACD is used here purely as an internal confirmation layer, not as a
    standalone strategy.  The design explicitly rejected MACD as a peer
    strategy because it is derived entirely from price and lags in trending
    markets.

    Returns a 3-tuple:
        macd_line   — difference between the fast and slow EMA
        signal_line — 9-period EMA of the MACD line
        histogram   — macd_line minus signal_line

    Strategy A uses the histogram (momentum direction of the pullback).
    Strategy B uses the MACD line itself (trend confirmation above zero).
    """
    ema_fast = ema(close, fast)
    ema_slow = ema(close, slow)
    macd_line = ema_fast - ema_slow
    signal_line = ema(macd_line, signal_period)
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def macd_low_signal(
    df: pd.DataFrame,
    fast: int = 3,
    slow: int = 21,
    signal_period: int = 3,
) -> pd.Series:
    """MACD signal line computed on the benchmark's daily LOW.

    This is the "benchmark exit signal" used by two mechanisms — the market
    regime gate (halts new entries) and the per-position drawdown protection
    (closes underwater positions, ratchets winners' stops).  Both read the same
    underlying indicator; only the parameters and the consecutive-day threshold
    differ between them.

    The LOW is used rather than the close because lows lead closes in downside
    momentum, so the signal turns negative earlier in a developing sell-off.
    Returns only the signal line (the 3rd MACD component is the one both
    mechanisms threshold against zero).  See
    walk_forward/sim_results/benchmark_exit_signal.md for the empirical basis.
    """
    _, signal_line, _ = macd(df["low"], fast, slow, signal_period)
    return signal_line


def sustained_negative(series: pd.Series, days: int) -> bool:
    """True when the last `days` values of `series` are all strictly below zero.

    The shared "red light" test for both benchmark-MACD mechanisms.  With
    days=1 it fires the moment the latest reading goes negative (no
    confirmation); higher values require a sustained run of negative readings,
    filtering out single-day flickers.  Returns False when the series is shorter
    than `days` (not enough history to confirm) or contains a NaN in the window.
    """
    if days < 1 or series is None or len(series) < days:
        return False
    tail = series.iloc[-days:]
    if tail.isna().any():
        return False
    return bool((tail < 0).all())


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average True Range using Wilder's smoothing (EWM with alpha = 1/period).

    True Range is the largest of:
        - Current high minus current low  (intraday range)
        - |Current high minus previous close|  (gap-up scenario)
        - |Current low  minus previous close|  (gap-down scenario)

    Wilder's original smoothing is equivalent to EWM with alpha = 1/period
    rather than the more common span formula.  This gives a slower-decaying
    average that more accurately reflects sustained volatility changes.

    Used for two purposes in this system:
        1. Stop placement: ensures the stop is at least 1.5×ATR below entry,
           so normal daily noise doesn't trigger it.
        2. Position sizing in the Risk Layer (not in this module).
    """
    high = df["high"]
    low = df["low"]
    close = df["close"]
    prev_close = close.shift(1)

    # Compute all three True Range components, then take the max row-wise
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)

    return tr.ewm(alpha=1 / period, adjust=False).mean()


def rs_line(close: pd.Series, benchmark_close: pd.Series) -> pd.Series:
    """Relative Strength line: stock price divided by benchmark price.

    An RS line that is rising means the stock is outperforming the index.
    An RS line that is falling means it is underperforming, even if the
    stock itself is going up.

    Benchmark is ^GSPC (S&P 500).  The benchmark index may not trade on every
    day the individual stock trades (different exchange calendars), so we
    forward-fill the benchmark to align the two series before dividing.

    The RS value is both an annotation on the signal and a hard filter:
    Strategies B, C and D reject signals whose RS line is not within
    rs_52wk_high_pct% of its own 52-week high (C and D also require a
    non-negative RS slope).
    """
    # Forward-fill handles calendar mismatches between stock and index
    aligned = benchmark_close.reindex(close.index, method="ffill")
    return close / aligned


def price_range(df: pd.DataFrame, bars: int) -> pd.Series:
    """Rolling high-low amplitude over `bars`: max(high) − min(low).

    The building block for both the structure-compression gate (a ratio of two
    such ranges at different window lengths) and the telescoping check (a chain
    of adjacent-scale range ratios).  Returned as a full Series so callers can
    read any bar; early positions are NaN until `bars` observations exist.
    """
    return df["high"].rolling(bars).max() - df["low"].rolling(bars).min()


def linreg_slope(values) -> float:
    """Least-squares slope of `values` regressed against 0, 1, …, n−1.

    Used by the RS-leadership gate (Strategies C and D) in place of the old
    two-point (today vs. N-bars-ago) comparison, which flipped on a single
    noisy print at either endpoint.  Fitting the whole window makes the slope
    robust to individual outliers.

    NaNs are dropped before fitting (their original x-positions are preserved,
    so gaps do not distort the spacing).  Returns NaN when fewer than two valid
    points remain — the caller treats a NaN slope as a failed gate.
    """
    y = np.asarray(values, dtype=float)
    mask = ~np.isnan(y)
    if mask.sum() < 2:
        return float("nan")
    x = np.arange(len(y))[mask]
    return float(np.polyfit(x, y[mask], 1)[0])


def rolling_linreg_slope(series: pd.Series, window: int) -> pd.Series:
    """Vectorized trailing least-squares slope — one value per bar over `window`.

    The whole-series equivalent of calling `linreg_slope(series.iloc[i-window+1 : i+1])`
    at every bar i, computed in closed form so it costs a handful of rolling sums
    instead of a Python callback per window (which would erase the speed-up the
    vectorized signal path exists to gain).

    Closed-form OLS with the within-window abscissa x = 0, 1, …, window-1 (constant
    across windows, so Σx and Σx² are constants):

        slope = (n·Σ(x·y) − Σx·Σy) / (n·Σx² − (Σx)²)

    Σ(x·y) is recovered from two plain rolling sums of the series and of
    (absolute_index · series), shifted by each window's absolute start index.

    Matches `linreg_slope` to float tolerance when the window has no interior NaN
    (true for the RS line after warm-up).  A window containing a NaN yields NaN,
    which upstream gates treat as a failed check — the same outcome as an
    unusable slope.  The first `window-1` bars are NaN (insufficient history).
    """
    n = window
    y = series.astype(float)
    t = pd.Series(np.arange(len(y), dtype=float), index=y.index)  # absolute bar positions
    sum_y = y.rolling(n).sum()
    sum_ty = (t * y).rolling(n).sum()
    start = t - (n - 1)                       # absolute start index of each trailing window
    sum_xy = sum_ty - start * sum_y           # Σ(x_within · y), x_within = 0..n-1
    sum_x = n * (n - 1) / 2.0
    sum_xx = (n - 1) * n * (2 * n - 1) / 6.0
    denom = n * sum_xx - sum_x * sum_x
    return (n * sum_xy - sum_x * sum_y) / denom


# ---------------------------------------------------------------------------
# IndicatorLibrary — named registry for pre-computation in SignalEngine
#
# Maps canonical string names to callables: (df: DataFrame, **kwargs) → Series.
# The engine collects the union of required indicators across all active
# strategies and calls compute() once per ticker in prepare() — before any
# day loop — so each series is available for fast lookups throughout the sim.
#
# MACD is decomposed into three separate entries so callers never need to
# unpack tuples; the engine calls each by name and stores the Series directly.
# ---------------------------------------------------------------------------

REGISTRY: dict[str, Callable] = {

    # -----------------------------------------------------------------------
    # Common — used by every trend-following strategy (A, B, C, D)
    # -----------------------------------------------------------------------

    # EMA chain: Guard A in the engine checks 21 > 50 > 100 > 200 alignment.
    # Individual strategies use specific EMAs for their own entry conditions.
    "ema_21":      lambda df, **_: ema(df["close"], 21),
    "ema_50":      lambda df, **_: ema(df["close"], 50),
    "ema_100":     lambda df, **_: ema(df["close"], 100),
    "ema_200":     lambda df, **_: ema(df["close"], 200),

    # ATR: used for the stop ATR-floor and the position manager's trailing stop.
    "atr_14":      lambda df, **_: atr(df, 14),

    # RS line: stock price / benchmark price.  Mandatory — benchmark_df must
    # be supplied to prepare(); strategies B, C, D filter on RS leadership.
    "rs_line":     lambda df, benchmark_df=None, **_: (
                       rs_line(df["close"], benchmark_df["close"])
                       if benchmark_df is not None else pd.Series(dtype=float)
                   ),

    # Average volume baseline: used for breakout volume confirmation (B, D)
    # and as a reference for the pivot dry-up gate (C, D).
    "vol_20d_avg": lambda df, **_: df["volume"].rolling(20).mean(),

    # -----------------------------------------------------------------------
    # Breakout / pivot reference — Strategies B, C, D
    # -----------------------------------------------------------------------

    # N-day highest high: the pivot level for breakout detection (B, D) and
    # pre-breakout proximity check (C).  Window comes from config.breakout_period
    # (passed by the engine); callers use iloc[-2] to read the pivot as of
    # yesterday (excludes today's bar) to avoid look-ahead bias.
    "high_50d":    lambda df, period=50, **_: df["high"].rolling(period).max(),

    # -----------------------------------------------------------------------
    # Momentum — Strategies A, B, C
    # -----------------------------------------------------------------------

    # MACD decomposed into three named entries so callers never unpack tuples.
    # Periods come from config (macd_fast/macd_slow/macd_signal_period), passed
    # by the engine; defaults preserve the standard 12/26/9 if not supplied.
    # Strategy A uses the histogram (pullback momentum direction); Strategies B
    # and C use the MACD line (trend confirmation).  Strategy D intentionally
    # excludes MACD — see strategy_d.py docstring.
    "macd_line":   lambda df, fast=12, slow=26, signal_period=9, **_: macd(df["close"], fast, slow, signal_period)[0],
    "macd_signal": lambda df, fast=12, slow=26, signal_period=9, **_: macd(df["close"], fast, slow, signal_period)[1],
    "macd_hist":   lambda df, fast=12, slow=26, signal_period=9, **_: macd(df["close"], fast, slow, signal_period)[2],

    # -----------------------------------------------------------------------
    # VCP setup-quality gates — Strategies C and D
    # -----------------------------------------------------------------------

    # Gate 1 — Structure compression: short-window range / long-window range.
    # Measures whether the terminal squeeze of a base is geometrically contained
    # within the full consolidation range.  Low ratio = tight terminal squeeze.
    # Window sizes default to 5 / 20 bars; configurable via structure_short_bars
    # and structure_long_bars in config.yaml.
    # Zero long-window range replaced with NaN so edge cases propagate cleanly.
    "structure_compression": lambda df, short_bars=5, long_bars=20, **_: (
        (df["high"].rolling(short_bars).max() - df["low"].rolling(short_bars).min()) /
        (df["high"].rolling(long_bars).max() - df["low"].rolling(long_bars).min())
        .replace(0, float("nan"))
    ),

    # Gate 2 — Accumulation character: fraction of rolling N-bar volume on
    # down-close days (close < prior close, not close < open).  Low ratio means
    # most base volume was accumulation (up-close) rather than distribution.
    # Window defaults to 20 bars; configurable via down_vol_bars in config.yaml.
    "down_vol_share": lambda df, down_vol_bars=20, **_: (
        df["volume"].where(df["close"] < df["close"].shift(1), 0.0)
        .rolling(down_vol_bars).sum()
        / df["volume"].rolling(down_vol_bars).sum().replace(0, float("nan"))
    ),

    # Gate 3 — Volume dry-up: recent-window avg volume / baseline avg volume.
    # Captures the supply exhaustion in the final days before the pivot:
    # sellers have gone quiet.  Ratio below the threshold means recent volume is
    # meaningfully below the long-term baseline.
    # Window sizes default to 5 / 50 bars; configurable via pivot_dryup_bars
    # and pivot_dryup_baseline_bars in config.yaml.
    "pivot_dryup_ratio": lambda df, dryup_bars=5, baseline_bars=50, **_: (
        df["volume"].rolling(dryup_bars).mean()
        / df["volume"].rolling(baseline_bars).mean().replace(0, float("nan"))
    ),

    # Absolute terminal tightness (Strategies C and D): the terminal squeeze's
    # high-low range as a fraction of price.  Complements structure_compression,
    # which is a RATIO (5d range / 20d range) and therefore scale-free — a low
    # ratio is achievable by a volatile name whose 20d denominator is large, so
    # the absolute terminal range can still be wide.  Empirically the ratio gate
    # correlates ~0 with the actual stop distance (+0.67 with abs range, -0.14
    # with structural stop %); most fired setups were 85% hard-capped.  This gate
    # requires the terminal contraction to be absolutely tight, not merely
    # relatively squeezed.  Window reuses structure_short_bars (5).
    "terminal_range_pct": lambda df, bars=5, **_: (
        (df["high"].rolling(bars).max() - df["low"].rolling(bars).min()) / df["close"]
    ),

    # Gate 5 — Telescoping check (Strategies C and D).  A proper VCP contracts
    # *progressively*: each contraction is tighter than the one before.  A single
    # tight terminal ratio (structure_compression) does not prove that shape.
    # We add a longer-horizon range pair and require the adjacent-scale ratios to
    # shrink monotonically as the window narrows:
    #     ratio_5_10 <= ratio_10_20 <= ratio_20_40
    # Stacking raw nested ranges would be a tautology (range(5) <= range(10) …
    # always holds); the signal is in the *ratios between adjacent scales*, which
    # are not automatically ordered.  Window sizes come from config: the 5/20 pair
    # reuses structure_short_bars / structure_long_bars, and the new 10/40 pair
    # uses telescope_short_bars / telescope_long_bars.  Zero denominators are
    # replaced with NaN so degenerate early bars propagate cleanly and fail the gate.
    "telescope_ratio_5_10": lambda df, short_bars=5, mid_bars=10, **_: (
        price_range(df, short_bars) / price_range(df, mid_bars).replace(0, float("nan"))
    ),
    "telescope_ratio_10_20": lambda df, mid_bars=10, long_bars=20, **_: (
        price_range(df, mid_bars) / price_range(df, long_bars).replace(0, float("nan"))
    ),
    "telescope_ratio_20_40": lambda df, long_bars=20, xlong_bars=40, **_: (
        price_range(df, long_bars) / price_range(df, xlong_bars).replace(0, float("nan"))
    ),
}


def compute(name: str, df: pd.DataFrame, **kwargs) -> pd.Series:
    """Compute a named indicator by looking it up in REGISTRY.

    Raises KeyError if the name is not registered.
    kwargs are forwarded to the indicator function (e.g. benchmark_df for rs_line).
    """
    if name not in REGISTRY:
        raise KeyError(
            f"Indicator '{name}' not found in REGISTRY. "
            f"Available: {sorted(REGISTRY.keys())}"
        )
    return REGISTRY[name](df, **kwargs)

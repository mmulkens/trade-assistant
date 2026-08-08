# ---------------------------------------------------------------------------
# permute.py — bar permutation for Monte Carlo permutation tests
#
# Produces a synthetic price series that is statistically indistinguishable from
# the real one in every respect EXCEPT the one thing every technical strategy
# claims to exploit: the ordering of the bars through time.
#
# Method (Masters' bar permutation).  Each bar is decomposed into four
# log-relative components:
#
#     r_o[i] = log(open[i])  - log(close[i-1])    the overnight gap
#     r_h[i] = log(high[i])  - log(open[i])       reach above the open
#     r_l[i] = log(low[i])   - log(open[i])       reach below the open
#     r_c[i] = log(close[i]) - log(open[i])       the candle body
#
# The gap series is shuffled with one permutation; the (r_h, r_l, r_c) triplet is
# shuffled with a second, INDEPENDENT permutation but always as a unit.  Shuffling
# the three intrabar components separately would manufacture impossible bars whose
# high sits below the close, and a null built from invalid bars is worthless.
#
# The series is then rebuilt cumulatively from the last real close before the
# permuted region.
#
# What survives:  the distribution of gaps, bodies, ranges and candle shapes, the
#                 secular volume level path, and — exactly — the total drift over
#                 the permuted region (see preserves_drift() and the note below).
# What is destroyed: trends, momentum, mean reversion, volatility clustering,
#                 seasonality; i.e. all serial dependence.
#
# WHY EXACT DRIFT PRESERVATION MATTERS.  Total log return over the region is
# sum(r_o) + sum(r_c).  Both are permuted multisets, so both sums are unchanged
# and the permuted series ends on the same price as the real one.  A strategy
# that merely holds a long position therefore scores the SAME on permuted data as
# on real data and correctly lands at p ~ 0.5.  This is the property that would
# have killed the Marubozu bracket result immediately: its "+0.49% per trade" was
# 11 days of market drift, and drift is exactly what a permutation cannot remove.
#
# Warmup.  Bars before `start_index` are copied through untouched so indicators
# have real history to initialise on.  The permuted region is [start_index, n).
# ---------------------------------------------------------------------------

from __future__ import annotations

from typing import Mapping, Sequence, Union

import numpy as np
import pandas as pd

OHLC = ("open", "high", "low", "close")

# Window for the volume level baseline (see _rebuild).  Must sit well above any
# indicator window a strategy might use (dry-up ratios run 4-20 bars) so the
# baseline captures the secular drift without absorbing the signal being tested.
VOL_BASELINE = 63

# A panel is any collection of frames; dict keys (tickers) are preserved on output.
PanelLike = Union[pd.DataFrame, Sequence[pd.DataFrame], Mapping[str, pd.DataFrame]]


# ---------------------------------------------------------------------------
# Index helpers
# ---------------------------------------------------------------------------

def resolve_start(df: pd.DataFrame, start) -> int:
    """Turn `start` into an integer row position, accepting a date or a position.

    Call sites overwhelmingly think in dates ("permute everything from 2021"), and
    hand-converting a date to a row number is exactly where off-by-one errors get
    introduced — so the conversion lives here instead.

    Returns the first row that will be permuted.  Must be >= 1: the reconstruction
    needs the previous bar's close as its anchor.
    """
    if start is None:
        return 1
    if isinstance(start, (int, np.integer)):
        pos = int(start)
    else:
        # searchsorted gives the first row on or after the requested date, so a
        # non-trading date resolves forward rather than silently missing.
        pos = int(df.index.searchsorted(pd.Timestamp(start)))
    if pos < 1:
        raise ValueError(
            f"start_index must be >= 1 (the bar before it anchors the rebuilt "
            f"series); got {pos}"
        )
    if pos >= len(df):
        raise ValueError(f"start_index {pos} is at or past the end of the frame ({len(df)} bars)")
    return pos


# ---------------------------------------------------------------------------
# Core: decompose -> shuffle -> rebuild
# ---------------------------------------------------------------------------

def _components(df: pd.DataFrame, start: int) -> dict[str, np.ndarray]:
    """Decompose the permutable region into log-relative bar components.

    All four arrays have length (n - start) and are aligned: element k describes
    the bar at row start + k.
    """
    o = np.log(df["open"].to_numpy(dtype=float))
    h = np.log(df["high"].to_numpy(dtype=float))
    l = np.log(df["low"].to_numpy(dtype=float))
    c = np.log(df["close"].to_numpy(dtype=float))

    return {
        # The gap of bar i is measured against bar i-1's close, hence the offset.
        "gap": o[start:] - c[start - 1:-1],
        "hi": h[start:] - o[start:],
        "lo": l[start:] - o[start:],
        "body": c[start:] - o[start:],
    }


def _rebuild(df: pd.DataFrame, start: int, comp: dict[str, np.ndarray],
             gap_order: np.ndarray, bar_order: np.ndarray) -> pd.DataFrame:
    """Rebuild a frame from shuffled components, cumulatively from the anchor close.

    `gap_order` and `bar_order` are independent permutations of range(m).  The
    intrabar triplet moves under `bar_order` as a unit so every emitted bar stays
    internally consistent (low <= open, close <= high).
    """
    m = len(gap_order)
    gap = comp["gap"][gap_order]
    hi, lo, body = comp["hi"][bar_order], comp["lo"][bar_order], comp["body"][bar_order]

    # log(close) of the last untouched bar — the price the synthetic series grows from.
    anchor = float(np.log(df["close"].iloc[start - 1]))

    # close[k] = anchor + sum_{t<=k} (gap[t] + body[t]).  Doing it as a cumulative
    # sum in log space keeps the chain exact and makes the drift identity obvious:
    # the final close depends only on the SUMS of gap and body, which shuffling
    # cannot change.
    step = gap + body
    close_log = anchor + np.cumsum(step)
    # open[k] sits one body below its own close, i.e. at the previous close + gap.
    open_log = close_log - body

    out = df.copy()
    idx = out.index[start:]
    out.loc[idx, "open"] = np.exp(open_log)
    out.loc[idx, "high"] = np.exp(open_log + hi)
    out.loc[idx, "low"] = np.exp(open_log + lo)
    out.loc[idx, "close"] = np.exp(close_log)
    if "volume" in out.columns:
        # Volume travels with the intrabar triplet — it belongs to the bar, not to
        # the date it happened to sit on.
        #
        # But it must be permuted RELATIVE to its local level, exactly as prices are.
        # Volume is strongly non-stationary (AAPL's median daily volume was 2.6x
        # higher in 2013 than in 2020), so shuffling raw levels drops 2013 volume
        # next to 2020 volume and inflates the dispersion inside every rolling
        # window.  Measured effect of doing that: a 4d/20d dry-up ratio below 0.70
        # fired on 6.1% of real bars but 12.3% of permuted ones — a doubled signal
        # rate created purely by the null construction.
        #
        # So: split volume into a slow level and a fast ratio, shuffle only the
        # ratio, and put the original level back. The level path survives intact
        # just like the price path does.
        vol = out["volume"].astype(float)
        base = vol.rolling(VOL_BASELINE, min_periods=1, center=True).median()
        base = base.replace(0, np.nan).ffill().bfill()
        ratio = (vol / base).to_numpy()
        # Cached volume is int64; the rebuilt series is fractional, so widen the
        # column rather than truncating every bar back to an integer.
        out["volume"] = vol
        out.loc[idx, "volume"] = base.to_numpy()[start:] * ratio[start:][bar_order]
    assert m == len(idx)
    return out


def _permute_one(df: pd.DataFrame, start: int,
                 gap_order: np.ndarray, bar_order: np.ndarray) -> pd.DataFrame:
    return _rebuild(df, start, _components(df, start), gap_order, bar_order)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def permute(data: PanelLike, start=None, seed=None, mode: str = "component") -> PanelLike:
    """Permute one frame or a whole panel, returning the same container type.

    Parameters
        data  — a DataFrame with open/high/low/close (volume optional), or a
                list/tuple/dict of such frames.
        start — first row to permute, as a row position or a date.  Everything
                before it is copied through untouched (indicator warmup).
        seed  — int or Generator; None draws fresh randomness.
        mode  — "component" (default, Masters) or "bar".  See below.

    MODE.  Both shuffle bars through time; they differ in what stays glued together.

      "component" — the gap series and the (r_h, r_l, r_c) triplet get INDEPENDENT
          permutations.  This is Masters' scheme and destroys the most structure,
          including the association between a bar's own gap and its body.  Side
          effect: a synthetic bar's close-to-close return mixes the gap of one
          source bar with the body of another, so the daily-return distribution and
          cross-sectional correlations are preserved only approximately.

      "bar" — the whole bar (gap and triplet together) moves as one unit, so the
          test is pure exchangeability of intact bars.  The daily-return multiset
          and, in panel mode, the cross-sectional correlation matrix are preserved
          essentially exactly.  Prefer this for multi-asset work, where a widened
          correlation structure would distort the null.

    Drift is preserved exactly in both modes.

    PANEL MODE — the important part.  All frames are permuted with ONE shared pair
    of shuffle orders, so synthetic day k draws bar pi(k) from every ticker at
    once.  That keeps the market factor and the cross-sectional correlation
    structure intact and destroys only time structure.

    Permuting each ticker independently would be a serious error: it would make
    the synthetic world far more diversifiable than the real one, narrowing the
    null distribution until mediocre strategies look significant.  (Same trap as
    the per-name null in the Marubozu study, where signals fired on 2.2 names at
    a time on market-wide days.)

    Ragged history: frames need not be complete, but they MUST share one index.
    A frame's rows with missing OHLC are excluded from its permutable set, and the
    shared order is restricted to the rows it does have, preserving relative order.
    Alignment is therefore exact between any two fully-overlapping tickers and
    degrades gracefully for names with shorter history.
    """
    if mode not in ("component", "bar"):
        raise ValueError(f"mode must be 'component' or 'bar', got {mode!r}")
    rng = seed if isinstance(seed, np.random.Generator) else np.random.default_rng(seed)

    def _orders(m: int) -> tuple[np.ndarray, np.ndarray]:
        gap = rng.permutation(m)
        return (gap, gap) if mode == "bar" else (gap, rng.permutation(m))

    if isinstance(data, pd.DataFrame):
        start_i = resolve_start(data, start)
        return _permute_one(data, start_i, *_orders(len(data) - start_i))

    is_map = isinstance(data, Mapping)
    keys = list(data.keys()) if is_map else None
    frames: list[pd.DataFrame] = list(data.values()) if is_map else list(data)
    if not frames:
        raise ValueError("permute() received an empty panel")

    ref = frames[0].index
    for f in frames[1:]:
        if not f.index.equals(ref):
            raise ValueError(
                "panel frames must share one index — align them (reindex to a "
                "common calendar) before permuting, otherwise the shared shuffle "
                "cannot preserve cross-sectional structure"
            )

    start_i = resolve_start(frames[0], start)
    shared_gap, shared_bar = _orders(len(ref) - start_i)

    out = []
    for f in frames:
        valid = f[list(OHLC)].iloc[start_i:].notna().all(axis=1).to_numpy()
        if valid.all():
            out.append(_permute_one(f, start_i, shared_gap, shared_bar))
            continue
        # Restrict the shared order to the rows this frame actually has, keeping
        # the shared relative order so co-movement survives where history overlaps.
        out.append(_permute_one(f, start_i,
                                _restrict(shared_gap, valid), _restrict(shared_bar, valid)))

    if is_map:
        return dict(zip(keys, out))
    return out


def _restrict(order: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Project a shared shuffle order onto one frame's valid rows.

    Returns a permutation of range(m) in which the frame's valid slots are filled,
    in shared order, from its valid sources; invalid slots keep their own position
    so the NaN bars stay where they were and never pollute a real slot.
    """
    m = len(order)
    src = order[valid[order]]            # shared order, keeping only valid sources
    out = np.arange(m)
    out[np.flatnonzero(valid)] = src
    return out


# ---------------------------------------------------------------------------
# Self-checks — used by the test script and cheap enough to call in anger
# ---------------------------------------------------------------------------

def preserves_drift(real: pd.DataFrame, perm: pd.DataFrame, start: int) -> float:
    """Absolute difference in total log return over the permuted region.

    Should be ~1e-12 (floating point only).  Anything larger means the
    decomposition or the rebuild has a leak.
    """
    a = np.log(real["close"].iloc[-1] / real["close"].iloc[start - 1])
    b = np.log(perm["close"].iloc[-1] / perm["close"].iloc[start - 1])
    return float(abs(a - b))


def bars_valid(df: pd.DataFrame) -> bool:
    """Every bar must satisfy low <= min(open, close) <= max(open, close) <= high."""
    o, h, l, c = (df[k].to_numpy(dtype=float) for k in OHLC)
    ok = np.isfinite(o) & np.isfinite(h) & np.isfinite(l) & np.isfinite(c)
    lo_ok = l[ok] <= np.minimum(o[ok], c[ok]) + 1e-9
    hi_ok = h[ok] >= np.maximum(o[ok], c[ok]) - 1e-9
    return bool(lo_ok.all() and hi_ok.all() and (h[ok] >= l[ok] - 1e-9).all())

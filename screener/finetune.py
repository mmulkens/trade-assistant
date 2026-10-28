# ---------------------------------------------------------------------------
# finetune.py — Base-dependent refinements (pipeline Step 5)
#
# Everything here needs the located base — it runs AFTER Step 4 and consumes
# `base_length` from the breakpoint optimiser.  That is the whole point of
# locating the base first: the windows are nested sub-segments of the actual
# consolidation, not fixed constants guessed ahead of time.
#
# Four refinements (design brief §4, Step 5):
#   - Telescoping range ratios with the ORDERING constraint
#     r(w1,w2) ≤ r(w2,w3) ≤ r(w3,w4) — an ordering, never a sum — on windows
#     derived from base_length.
#   - Strict-persistence tightness: EVERY bar in the final window inside a narrow
#     band, not an averaged band.
#   - Base-scoped volume dry-up: real dry-up measured within the located base
#     (distinct from the crude Step-3 trailing version).
#   - Pivot geometry: distance from pivot, final-contraction depth, base-length
#     sanity — with depth normalised on PRE-CONTRACTION ATR100, never in-base
#     volatility (that would be circular).
#
# Design rules:
#   - Pure functions over a pre-sliced (as-of) DataFrame + the base geometry.
#   - Range math reuses signal_engine.indicators.price_range (no re-implementation).
#   - A refinement can be read as a gate OR a pure diagnostic; which ones gate is
#     the orchestrator's config call.  Values are always returned.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from signal_engine import indicators as ind


@dataclass
class FinetuneResult:
    """All Step-5 refinement outputs for one name's located base.

    Booleans are the gate decisions; the accompanying numbers are logged for
    calibration.  Mirrors the output-schema fields in the design brief §9.
    """
    telescope_ok: bool
    telescope_r1: float          # range(w1)/range(w2)  (innermost pair)
    telescope_r2: float          # range(w2)/range(w3)
    telescope_r3: float          # range(w3)/range(w4)  (outermost pair)
    tightness_ok: bool
    max_daily_range_pct: float   # worst single-bar range in the final window (%)
    per_contraction_dryup: float  # late-base / early-base down-volume ratio
    dist_from_pivot_pct: float   # how far below the base pivot the as-of close sits (%)
    final_contraction_depth_atr: float  # final-window depth in pre-contraction ATR100 units
    base_length_ok: bool


def _nested_windows(base_length: int, fractions: list[float], min_window: int) -> list[int]:
    """Nested sub-window lengths from base_length, floored and de-duplicated.

    Each fraction scales the located base length; results below `min_window`
    are raised to it, and the list is forced strictly increasing (a degenerate
    base can collapse two fractions onto the same length) by bumping each window
    to at least one bar beyond the previous.  Four strictly-increasing windows
    are required for the three telescoping ratios; fewer → the caller treats the
    telescope as not evaluable.
    """
    raw = [max(min_window, int(round(base_length * f))) for f in fractions]
    out: list[int] = []
    for w in raw:
        if out and w <= out[-1]:
            w = out[-1] + 1
        out.append(w)
    return out


def telescoping(
    df: pd.DataFrame,
    base_length: int,
    *,
    fractions: list[float],
    min_window: int,
) -> tuple[bool, list[float], list[int]]:
    """Telescoping ordering check on windows derived from the located base.

    Builds four nested windows w1<w2<w3<w4 = fractions × base_length (default
    ⅛, ¼, ½, 1 of the base), measures each window's high-low amplitude ending at
    the as-of bar, and forms the three adjacent-scale ratios:

        r1 = range(w1)/range(w2),  r2 = range(w2)/range(w3),  r3 = range(w3)/range(w4)

    A genuine VCP contracts PROGRESSIVELY, so the inner (more recent, smaller)
    contraction must be at least as tight relative to its neighbour as the outer
    ones:  r1 ≤ r2 ≤ r3.  Stacking raw nested ranges would be a tautology
    (range(w1) ≤ range(w2) always); the signal is in the ratios BETWEEN adjacent
    scales, which are not automatically ordered.

    Returns (ok, [r1, r2, r3], [w1, w2, w3, w4]).  ok is False if the base is too
    short to form four distinct windows or any range is zero/NaN.
    """
    windows = _nested_windows(base_length, fractions, min_window)
    if len(windows) < 4 or windows[-1] > len(df):
        return False, [float("nan")] * 3, windows

    ranges = [float(ind.price_range(df, w).iloc[-1]) for w in windows]
    if any(np.isnan(r) or r <= 0 for r in ranges):
        return False, [float("nan")] * 3, windows

    r1 = ranges[0] / ranges[1]
    r2 = ranges[1] / ranges[2]
    r3 = ranges[2] / ranges[3]
    ok = (r1 <= r2) and (r2 <= r3)
    return ok, [r1, r2, r3], windows


def tightness_strict(
    df: pd.DataFrame,
    base_length: int,
    *,
    final_fraction: float,
    min_window: int,
    band_pct: float,
) -> tuple[bool, float]:
    """Strict-persistence tightness over the final window of the base.

    The final window is `final_fraction` × base_length (floored at min_window).
    Tightness is PERSISTENCE, not an average: every single bar in that window
    must have a high-low range ≤ band_pct of its close.  One wide bar fails the
    gate even if the window's mean range is small — a single violent day is
    exactly the supply shock a tight base is supposed to be free of.

    Returns (ok, worst_bar_range_pct) where the second value is the largest
    single-bar range% in the window (the binding bar), for calibration.
    """
    w = max(min_window, int(round(base_length * final_fraction)))
    if w > len(df):
        return False, float("nan")
    tail = df.iloc[-w:]
    daily_range_pct = (tail["high"] - tail["low"]) / tail["close"] * 100.0
    worst = float(daily_range_pct.max())
    ok = bool((daily_range_pct <= band_pct).all()) and not np.isnan(worst)
    return ok, worst


def base_scoped_dryup(
    df: pd.DataFrame,
    base_length: int,
) -> float:
    """Volume dry-up measured WITHIN the located base (late half vs early half).

    Splits the base into an earlier and a later half and compares the average
    DOWN-day volume (volume on bars that closed below the prior bar) of the late
    half to that of the early half:

        ratio = mean(down-volume, late base) / mean(down-volume, early base)

    A ratio well below 1 means selling pressure dried up as the base matured —
    the supply-exhaustion signature a VCP is built on.  This is the base-scoped
    counterpart to the crude Step-3 trailing dry-up: both windows are nested in
    the actual consolidation rather than fixed constants.

    Returns the ratio (nan if either half has no down-day volume).  A full
    per-contraction-leg version — dry-up measured on each individual pullback —
    is a deferred refinement; this late-vs-early split is the v1 proxy and is
    reported as a diagnostic value, gated only if the orchestrator opts in.
    """
    base = df.iloc[-base_length:] if base_length <= len(df) else df
    if len(base) < 4:
        return float("nan")
    down_vol = base["volume"].where(base["close"] < base["close"].shift(1), 0.0)
    half = len(base) // 2
    early = down_vol.iloc[:half]
    late = down_vol.iloc[half:]
    early_mean = float(early[early > 0].mean()) if (early > 0).any() else float("nan")
    late_mean = float(late[late > 0].mean()) if (late > 0).any() else float("nan")
    if np.isnan(early_mean) or np.isnan(late_mean) or early_mean <= 0:
        return float("nan")
    return late_mean / early_mean


def pivot_geometry(
    df: pd.DataFrame,
    base_length: int,
    atr100: pd.Series,
    *,
    final_fraction: float,
    min_window: int,
    min_base: int,
    max_base: int,
) -> tuple[float, float, bool]:
    """Pivot distance, final-contraction depth, and base-length sanity.

    - Pivot = the highest high over the located base (the resistance the setup
      is coiling under).  `dist_from_pivot_pct` = how far below it the as-of
      close sits, as a %.  Negative would mean price is already above the pivot.
    - Final-contraction depth = the high-low amplitude of the final window,
      normalised on PRE-CONTRACTION ATR100 — the ATR100 reading at the bar where
      the base begins, i.e. BEFORE the contraction compresses volatility.  Using
      in-base ATR would be circular (the base is tight *because* volatility
      fell, so dividing by in-base ATR hides exactly what we want to measure).
      Depth is therefore in units of "normal" pre-base daily ranges.
    - base_length_ok: the located base length lies within [min_base, max_base].

    Returns (dist_from_pivot_pct, final_contraction_depth_atr, base_length_ok).
    """
    base = df.iloc[-base_length:] if base_length <= len(df) else df
    close = float(df["close"].iloc[-1])
    pivot = float(base["high"].max())
    dist_from_pivot_pct = (1.0 - close / pivot) * 100.0 if pivot > 0 else float("nan")

    # Pre-contraction ATR100: the reading at the base's first bar.  base_length
    # bars back from the as-of bar is the knot; index -1-base_length is the bar
    # just before the base, which is squarely pre-contraction.
    idx = -1 - base_length
    pre_atr = (
        float(atr100.iloc[idx])
        if atr100 is not None and len(atr100) >= base_length + 1
        else float("nan")
    )

    w = max(min_window, int(round(base_length * final_fraction)))
    final = df.iloc[-w:] if w <= len(df) else df
    final_range = float(final["high"].max() - final["low"].min())
    depth_atr = final_range / pre_atr if (not np.isnan(pre_atr) and pre_atr > 0) else float("nan")

    base_length_ok = min_base <= base_length <= max_base
    return dist_from_pivot_pct, depth_atr, base_length_ok


def finetune(
    df: pd.DataFrame,
    base_length: int,
    atr100: pd.Series,
    *,
    telescope_fractions: list[float],
    telescope_min_window: int,
    final_fraction: float,
    final_min_window: int,
    tightness_band_pct: float,
    min_base: int,
    max_base: int,
) -> FinetuneResult:
    """Run every Step-5 refinement on the located base and collect the outputs.

    Pure assembly over the functions above; the orchestrator decides which of
    the returned booleans act as hard gates and which stay diagnostic.
    """
    tele_ok, tele_ratios, _windows = telescoping(
        df, base_length, fractions=telescope_fractions, min_window=telescope_min_window
    )
    tight_ok, worst_range = tightness_strict(
        df, base_length, final_fraction=final_fraction,
        min_window=final_min_window, band_pct=tightness_band_pct,
    )
    dryup = base_scoped_dryup(df, base_length)
    dist_pivot, depth_atr, base_len_ok = pivot_geometry(
        df, base_length, atr100, final_fraction=final_fraction,
        min_window=final_min_window, min_base=min_base, max_base=max_base,
    )

    return FinetuneResult(
        telescope_ok=tele_ok,
        telescope_r1=tele_ratios[0],
        telescope_r2=tele_ratios[1],
        telescope_r3=tele_ratios[2],
        tightness_ok=tight_ok,
        max_daily_range_pct=worst_range,
        per_contraction_dryup=dryup,
        dist_from_pivot_pct=dist_pivot,
        final_contraction_depth_atr=depth_atr,
        base_length_ok=base_len_ok,
    )

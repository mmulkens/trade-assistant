# ---------------------------------------------------------------------------
# hawkes_vol.py — volatility-expansion breakout, direction taken from the quiet
#                 phase that preceded it
#
# THE HYPOTHESIS: after a stretch of unusually compressed range, the first
# volatility explosion confirms the direction that quietly formed during the
# compression, and that direction persists until volatility collapses again.
#
# WHAT THE "HAWKES PROCESS" ACTUALLY IS HERE.  The recursion
#     H[i] = H[i-1] * exp(-kappa) + x[i],   scaled by kappa
# is an exponentially weighted decaying sum of x — an EWMA of normalised range
# with timescale 1/kappa.  No arrival intensity is fitted and no self-excitation
# is estimated, so the name promises more machinery than is present.  It is a
# perfectly good volatility measure; it is just an EWMA.  Practical consequence:
# `kappa` and `norm_lookback` are partly the same knob (both set a smoothing
# timescale), so neighbouring cells of the grid are more correlated than their
# count suggests.
#
# WHY THIS SURVIVES A PERMUTATION TEST BETTER THAN vcp_compression DID.
# Both select the tail of a rolling statistic, which permutation distorts — but
# the distortion enters very differently:
#
#   vcp_compression tested against FIXED absolute thresholds.  Permutation shrinks
#   the dispersion of rolling statistics, so a fixed threshold was reached half as
#   often in the null world (frequency ratio 0.57) and the comparison collapsed.
#
#   Here the thresholds are ROLLING PERCENTILES OF H ITSELF.  If H's dispersion
#   shrinks, p5 and p95 shrink with it.  The rule is self-normalising, so the
#   crossing rate is governed by H's PERSISTENCE rather than its spread.  That
#   still differs between the two worlds — real volatility clusters, so H makes
#   long excursions, while permuted H flickers — and verify_frequency() below
#   measures exactly that before any run is spent.
#
# AND THE PREDICTIVE LEG IS CLEANLY TESTABLE.  The Hawkes leg only decides WHEN
# to look; what is actually bet on is the sign of the price change during the
# quiet phase, i.e. time-series momentum.  That is squarely in the testable
# column: its edge lives in the ordering of bars, which is what gets destroyed.
#
# OBJECTIVE: Sharpe, not profit factor.  This is a long/short exposure series, not
# a set of discrete trades, and thrust demonstrated the failure mode PF invites
# here — the max-over-grid null was won by whichever cell sat closest to the
# min_trades floor, where PF is noisiest.  Sharpe over thousands of bars is stable.
#
# GRID DELIBERATELY SMALL (15).  The percentile pair is fixed at 5/95 rather than
# tuned.  Dimensions set the height of the null and resolution barely does; thrust
# searched 1176 cells and had to clear a null of 2.275 as a result.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np
import pandas as pd

from ..spec import SimResult, Strategy

LOOKBACK_GRID = [42, 84, 168]            # ATR window AND rolling-percentile window
KAPPA_GRID = [0.05, 0.1, 0.2, 0.3, 0.5]  # decay; memory ~ 1/kappa bars

P_LOW, P_HIGH = 0.05, 0.95               # fixed, not tuned — see header


class HawkesVol(Strategy):
    name = "hawkes_vol"
    # Longest ATR window (168) plus the longest percentile window (168) must both
    # fill before the first decision, so no signal is ever taken on a partially
    # warmed indicator.  Also the permutation start: bars before this stay real.
    warmup = 336
    min_trades = 100
    objective = "sharpe"

    param_space = {"lookback": LOOKBACK_GRID, "kappa": KAPPA_GRID}

    # -- data ------------------------------------------------------------
    def _panel(self, data):
        if isinstance(data, pd.DataFrame):
            frames = {"_": data}
        elif isinstance(data, dict):
            frames = data
        else:
            frames = {str(i): f for i, f in enumerate(data)}
        get = lambda k: pd.DataFrame({t: f[k] for t, f in frames.items()})
        return (get("high"), get("low"), get("close"))

    def _prepare(self, data):
        H_, L_, C_ = self._panel(data)
        lh, ll, lc = (np.log(x.astype(float)) for x in (H_, L_, C_))

        # True range on LOG prices, as in the source: the gap between bars counts,
        # so an overnight jump registers as range rather than being invisible.
        # fmax rather than maximum so the first bar (no previous close) falls back
        # to high-low instead of turning the whole column into NaN.
        a_h, a_l, a_c = (x.to_numpy(dtype=float) for x in (lh, ll, lc))
        pc = np.full_like(a_c, np.nan)
        pc[1:] = a_c[:-1]
        tr = np.fmax(a_h - a_l, np.fmax(np.abs(a_h - pc), np.abs(a_l - pc)))

        close = C_.to_numpy(dtype=float)
        bar_ret = np.full_like(close, np.nan)
        bar_ret[1:] = close[1:] / close[:-1] - 1.0

        return {"tr": pd.DataFrame(tr), "range": a_h - a_l, "close": close,
                "bar_ret": np.nan_to_num(bar_ret), "T": len(close),
                "N": close.shape[1], "cols": list(lh.columns)}

    # -- indicator -------------------------------------------------------
    def _hawkes(self, P, lookback: int, kappa: float) -> np.ndarray:
        """Normalised range, then the exponentially decaying sum of it."""
        # Wilder's RMA, which is what ta.atr uses by default.
        atr = P["tr"].ewm(alpha=1.0 / lookback, adjust=False,
                          min_periods=lookback).mean().to_numpy(dtype=float)
        norm = P["range"] / np.where(atr > 0, atr, np.nan)

        # H[i] = H[i-1]*alpha + norm[i], restarting from the first finite value.
        # ewm(adjust=False) is exactly this recursion, and it skips leading NaNs
        # per column, which is the ragged-panel behaviour we want.
        alpha = float(np.exp(-kappa))
        h = pd.DataFrame(norm).ewm(alpha=1.0 - alpha, adjust=False).mean()
        # ewm's mean divides by (1-alpha); the source keeps a raw sum scaled by
        # kappa.  Undo the division, then apply the source's scaling.
        return (h.to_numpy(dtype=float) / (1.0 - alpha)) * kappa

    def _positions(self, P, lookback: int, kappa: float) -> np.ndarray:
        """The state machine, vectorised across names and looped over bars.

        State per name: the last bar on which H sat below p5, and the currently
        held direction.  A position opens only on the bar H CROSSES above p95
        (not on every bar it stays there), and closes when H drops below p5.
        """
        H = self._hawkes(P, lookback, kappa)
        Hs = pd.DataFrame(H)
        qlo = Hs.rolling(lookback, min_periods=lookback).quantile(P_LOW).to_numpy()
        qhi = Hs.rolling(lookback, min_periods=lookback).quantile(P_HIGH).to_numpy()

        T, N = H.shape
        close = P["close"]
        pos = np.zeros((T, N))
        last_below = np.full(N, -1, dtype=np.int64)
        cur = np.zeros(N)
        prev_above = np.zeros(N, dtype=bool)

        for i in range(self.warmup, T):
            h, lo, hi = H[i], qlo[i], qhi[i]
            below = h < lo                      # NaN compares False: warmup is inert
            above = h > hi

            cur = np.where(below, 0.0, cur)     # volatility collapse = exit
            last_below = np.where(below, i, last_below)

            cross = above & ~prev_above & (last_below >= 0)
            if cross.any():
                j = np.flatnonzero(cross)
                ref = close[last_below[j], j]
                now = close[i, j]
                chg = now - ref
                # A name whose reference bar is missing gets no position rather
                # than a coin flip on NaN.
                good = np.isfinite(chg)
                cur[j[good]] = np.where(chg[good] > 0, 1.0, -1.0)
            pos[i] = cur
            prev_above = above
        return pos

    # -- scoring ---------------------------------------------------------
    def _run(self, P, lookback: int, kappa: float) -> SimResult:
        pos = self._positions(P, lookback, kappa)

        held = np.zeros_like(pos)
        held[1:] = pos[:-1]                     # decided on i, held over i+1
        pnl = held * P["bar_ret"]

        # Equal weight across whatever is open on that bar; flat bars contribute 0.
        active = held != 0
        n_act = active.sum(axis=1)
        port = np.where(n_act > 0, pnl.sum(axis=1) / np.maximum(n_act, 1), 0.0)

        # A direction flip counts as a new entry: it is a fresh decision.
        entry = (pos != 0) & (pos != held)
        ii, _ = np.where(entry)
        return SimResult(returns=port, n_trades=int(entry.sum()),
                         exposure=float(active.mean()), sequential=True,
                         bar_index=ii if ii.size else None)

    def simulate(self, data, lookback, kappa) -> SimResult:
        P = data if isinstance(data, dict) and "tr" in data else self._prepare(data)
        return self._run(P, lookback, kappa)

    def simulate_grid(self, data):
        P = self._prepare(data)
        for params in self.grid():
            yield params, self._run(P, **params)


def verify_frequency(data, seed: int = 0, mode: str = "bar") -> list[str]:
    """Does the rule fire at a comparable rate on permuted bars?

    THE GATE THIS EXISTS FOR.  vcp_compression produced a perfectly respectable
    p-value that meant nothing, because its gates fired 0.57x as often in the null
    world: the two sides were not comparable populations.  A percentile rule should
    be far better behaved, but "should" is not a measurement.  Ratios near 1.0 mean
    the p-value can be read at face value; a large divergence means it cannot,
    and that is worth knowing BEFORE spending a run rather than after.

    Reports entry counts and time-in-market, per configuration.
    """
    from ..permute import permute

    s = HawkesVol()
    real = s._prepare(data)
    synth = s._prepare(permute(data, start=s.warmup, seed=seed, mode=mode))
    rows = []
    for params in s.grid():
        a, b = s._run(real, **params), s._run(synth, **params)
        rows.append(
            f"lookback {params['lookback']:>4}  kappa {params['kappa']:<5}  "
            f"entries real {a.n_trades:>6} vs perm {b.n_trades:>6}  "
            f"ratio {b.n_trades / max(a.n_trades, 1):.3f}   "
            f"exposure {a.exposure:.3f} vs {b.exposure:.3f}")
    return rows

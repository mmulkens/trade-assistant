# ---------------------------------------------------------------------------
# thrust.py — a volume-backed bullish Marubozu, preceded by a green bar
#
# THE HYPOTHESIS: a strong up-close on unusually heavy volume, one day after
# another green bar, marks the start of a short move.  Two variants of the prior
# bar are in play and the grid decides between them rather than the analyst:
#   "solid"      — a solid green body (strength stacked on strength)
#   "indecision" — a small green body (a pause, then the thrust breaks it)
#   "any_green"  — no shape requirement, the neutral middle
#
# WHY THIS SHAPE OF STRATEGY.  Every gate except the volume one is single-bar
# geometry, and permutation preserves the multiset of bars exactly — measured on
# this data, "body >= 0.90" fired 6929 times real vs 6927 permuted, and the prior-
# bar condition 117382 vs 117406.  Only the volume ratio drifts (55301 vs 61121,
# +10.5%), because destroying volume clustering leaves a heavy bar sitting among
# normal ones and inflates its ratio to the trailing average.  That is a real
# caveat but an order of magnitude milder than the VCP compression gates (0.57).
#
# HAMMER / INVERTED HAMMER WERE DROPPED — on sample size, not on performance,
# which is why the choice is legitimate.  With the prior bar required to be a
# hammer, the full conjunction fires 63 times at the loosest volume threshold and
# 17 at the tightest, so every cell would fall below min_trades and contribute
# nothing but a wider null.  Their forward returns were never inspected.
#
# EXIT: fixed horizon, no stop.  A stop would interact with the volatility
# clustering permutation destroys; a fixed horizon does not.
#
# ENTRY: the NEXT bar's open.  The Marubozu's body ratio is only settled by its
# own close, so that close is not tradeable on the signal itself.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np
import pandas as pd

from ..spec import SimResult, Strategy

BODY_GRID = [round(0.90 + 0.01 * i, 2) for i in range(7)]      # 0.90 .. 0.96
VOL_GRID = [round(1.40 + 0.10 * i, 2) for i in range(7)]       # 1.40 .. 2.00
HOLD_GRID = list(range(3, 11))                                 # 3 .. 10
PREV_GRID = ["any_green", "solid", "indecision"]

INDECISION_MAX = 0.35   # body/range at or below this = a pause bar
SOLID_WICK_MAX = 0.20   # both wicks this short => body >= 60%, a solid bar
VOL_LOOKBACK = 5


class Thrust(Strategy):
    name = "thrust"
    warmup = 25
    min_trades = 100
    objective = "pf"

    param_space = {"body_min": BODY_GRID, "vol_mult": VOL_GRID,
                   "hold": HOLD_GRID, "prev": PREV_GRID}

    def _prepare(self, data):
        if isinstance(data, pd.DataFrame):
            frames = {"_": data}
        elif isinstance(data, dict):
            frames = data
        else:
            frames = {str(i): f for i, f in enumerate(data)}
        get = lambda k: pd.DataFrame({t: f[k] for t, f in frames.items()})
        O, H, L, C, V = (get(k) for k in ("open", "high", "low", "close", "volume"))
        o, h, l, c = (x.to_numpy(dtype=float) for x in (O, H, L, C))
        rng = (H - L).replace(0, np.nan).to_numpy()

        body = (c - o) / rng
        green = c > o
        mid = (h + l) / 2.0
        upper, lower = (h - c) / rng, (o - l) / rng

        nn = lambda x: np.nan_to_num(x, nan=False)
        prev = lambda x: np.vstack([np.zeros((1, x.shape[1]), bool), nn(x)[:-1]])
        prev_masks = {
            "any_green": prev(green),
            # Solid: both wicks short, so the body spans at least 60% and straddles
            # the midpoint. (Matthias called this a spinning top; a spinning top is
            # the opposite shape — small body, long wicks — so it is named for what
            # it actually is.)
            "solid": prev(green & (upper <= SOLID_WICK_MAX) & (lower <= SOLID_WICK_MAX)
                          & (o < mid) & (c > mid)),
            "indecision": prev(green & (body <= INDECISION_MAX)),
        }

        # Trailing average volume EXCLUDING the signal bar, so the ratio is not
        # measured against a window containing the spike it is testing for.
        av = V.shift(1).rolling(VOL_LOOKBACK).mean().replace(0, np.nan)
        vol_ratio = (V / av).to_numpy()

        return {"body": body, "green": nn(green), "vol_ratio": vol_ratio,
                "prev": prev_masks, "O": o, "C": c, "n": len(c)}

    def _run(self, P, body_min, vol_mult, hold, prev) -> SimResult:
        nn = lambda x: np.nan_to_num(x, nan=False)
        sig = (nn(P["body"] >= body_min) & P["green"]
               & nn(P["vol_ratio"] >= vol_mult) & P["prev"][prev])
        ii, jj = np.where(sig)
        # Entry on the next bar's open; exit `hold` bars after the signal bar.
        keep = (ii >= self.warmup) & (ii + hold < P["n"]) & (ii + 1 < P["n"])
        ii, jj = ii[keep], jj[keep]
        entry, exit_px = P["O"][ii + 1, jj], P["C"][ii + hold, jj]
        ok = np.isfinite(entry) & np.isfinite(exit_px) & (entry > 0)
        r = exit_px[ok] / entry[ok] - 1.0
        return SimResult(returns=r, n_trades=len(r), exposure=float("nan"),
                         sequential=False, bar_index=ii[ok])

    def simulate(self, data, body_min, vol_mult, hold, prev) -> SimResult:
        P = data if isinstance(data, dict) and "vol_ratio" in data else self._prepare(data)
        return self._run(P, body_min, vol_mult, hold, prev)

    def simulate_grid(self, data):
        P = self._prepare(data)
        for params in self.grid():
            yield params, self._run(P, **params)

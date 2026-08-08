# ---------------------------------------------------------------------------
# gapfade.py — buy after a large downward opening gap, hold a fixed horizon
#
# THE HYPOTHESIS: a large overnight drop is followed by a better-than-baseline
# multi-day return.  Part of the short-term reversal literature (Jegadeesh 1990,
# Lehmann 1990), and we have our own hint: the candle-strength ladder in
# marubozu_macd_study_2026-08.md found weak bars predicted better than strong ones.
#
# WHY THIS DESIGN IS UNUSUALLY CLEAN FOR A PERMUTATION TEST.  The signal condition
# is a property of ONE bar (its opening gap), and permutation preserves the multiset
# of gaps exactly — so the number of signals is (up to a small edge effect, measured
# in verify_frequency below) identical in the real and synthetic worlds.  The
# trade-count divergence that invalidated the VCP study cannot arise here.
# Requires mode="bar" so a bar travels as a unit.
#
# TIMING — the part that decides whether this is executable at all.  The gap is
# known at the OPEN of bar t, but you cannot condition on it and trade that same
# open: you only learn the gap as the open prints.  So entry is the CLOSE of bar t,
# by which point the open is history.  That deliberately forgoes the intraday
# recovery on the gap bar itself, which is likely the largest part of the effect but
# cannot be honestly backtested from daily bars — modelling it would mean pretending
# you were filled at an open you could not have acted on.
#
# THRESHOLD IN RAW PERCENT, not volatility-normalised.  Normalising by ATR is
# economically nicer (a raw threshold mostly selects volatile names) but ATR is a
# rolling mean, and permutation shrinks the dispersion of rolling statistics — which
# would degrade the very frequency match that makes this design clean.  The
# "selects volatile names" property is preserved on both sides, so it does not bias
# the p-value; only the economics, which Tier 2 can refine.
#
# No stop: a fixed-horizon exit has no interaction with the volatility clustering
# that permutation destroys.
#
# Grid deliberately small (48).  Dimensions raise the null; resolution barely does.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np
import pandas as pd

from ..spec import SimResult, Strategy

GAP_GRID = [-0.0075, -0.01, -0.015, -0.02, -0.025, -0.03, -0.04, -0.05]
HOLD_GRID = [1, 2, 3, 5, 10, 20]


class GapFade(Strategy):
    name = "gapfade"
    warmup = 25               # no indicator needs more; keeps most bars permutable
    min_trades = 100
    objective = "pf"          # discrete trades, each a win or a loss

    param_space = {"gap_max": GAP_GRID, "hold": HOLD_GRID}

    def _prepare(self, data):
        if isinstance(data, pd.DataFrame):
            frames = {"_": data}
        elif isinstance(data, dict):
            frames = data
        else:
            frames = {str(i): f for i, f in enumerate(data)}
        O = pd.DataFrame({t: f["open"] for t, f in frames.items()}).to_numpy()
        C = pd.DataFrame({t: f["close"] for t, f in frames.items()}).to_numpy()
        gap = np.full_like(O, np.nan)
        gap[1:] = O[1:] / C[:-1] - 1.0
        return {"gap": gap, "C": C, "n": len(C)}

    def _run(self, P, gap_max: float, hold: int) -> SimResult:
        sig = np.nan_to_num(P["gap"] <= gap_max, nan=False)
        ii, jj = np.where(sig)
        keep = (ii >= self.warmup) & (ii < P["n"] - hold)
        ii, jj = ii[keep], jj[keep]
        C = P["C"]
        entry, exit_px = C[ii, jj], C[ii + hold, jj]
        ok = np.isfinite(entry) & np.isfinite(exit_px) & (entry > 0)
        r = exit_px[ok] / entry[ok] - 1.0
        return SimResult(returns=r, n_trades=len(r), exposure=float("nan"),
                         sequential=False, bar_index=ii[ok])

    def simulate(self, data, gap_max, hold) -> SimResult:
        P = data if isinstance(data, dict) and "gap" in data else self._prepare(data)
        return self._run(P, gap_max, hold)

    def simulate_grid(self, data):
        """Prepare the panel once, then sweep the 48 configurations."""
        P = self._prepare(data)
        for params in self.grid():
            yield params, self._run(P, **params)


def verify_frequency(data, seed: int = 0) -> list[str]:
    """Check the claim that permutation preserves the signal count.

    The gap multiset is preserved exactly inside the permuted region, so counts
    should match almost exactly.  A small residual is expected and benign: the
    `ii < n - hold` filter clips the tail of the series, and permutation can move a
    gap into or out of that clipped zone.  Returns human-readable rows.
    """
    from ..permute import permute

    s = GapFade()
    real = s._prepare(data)
    synth = s._prepare(permute(data, start=s.warmup, seed=seed, mode="bar"))
    rows = []
    for gap_max in GAP_GRID:
        for hold in (1, 20):
            a = s._run(real, gap_max, hold).n_trades
            b = s._run(synth, gap_max, hold).n_trades
            rows.append(f"gap<={gap_max:+.4f} hold={hold:<3} real {a:>6}  "
                        f"permuted {b:>6}   ratio {b / max(a, 1):.4f}")
    return rows

# ---------------------------------------------------------------------------
# volscale.py — CALIBRATION STRATEGY: the framework's known-POSITIVE control
#
# "Scale exposure inversely to recently realised volatility."
#
# WHY THIS ONE, AND NOT A LOOK-AHEAD ORACLE.  The obvious positive control — a
# strategy that peeks at tomorrow's return — DOES NOT WORK HERE, and the reason is
# worth stating because it is a real limitation of the whole method:
#
#     A permutation test cannot detect look-ahead bias.
#
# A cheating rule exploits the synthetic series exactly as well as the real one
# (it peeks at whatever bar now sits next), so it scores just as high under the
# null and lands at p ~ 0.5.  Permutation tests ask whether the ORDERING of bars
# carries information exploitable by rules that only look backwards.  Look-ahead
# has to be caught by code review, not by statistics.
#
# So the positive control must exploit REAL serial structure using only past data.
# Volatility clustering is the best candidate in equities: it is among the most
# robust empirical regularities in finance, it is destroyed by permutation, and
# scaling exposure by trailing realised vol is the textbook way to harvest it
# (Moreira & Muir's volatility-managed portfolios).
#
# Expected: PASSES.  If it fails, our null is destroying more than the hypothesis
# requires, or the engine is wrong — because if this framework cannot see
# volatility clustering, it cannot see anything.
#
# min_trades = 1 deliberately: exposure here is continuous, so the 0 -> non-zero
# "entry" count is meaningless and the usual guard would disqualify the grid.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np
import pandas as pd

from ..spec import SimResult, Strategy, from_positions

CAP = 1.0       # long-only, unlevered: scaling can only ever de-risk


class VolScale(Strategy):
    name = "volscale"
    warmup = 250
    min_trades = 1
    # Calibration controls test the instrument, not the market, so the per-year rate
    # floor is switched off for them: it is calibrated for panel studies and would
    # disqualify every configuration of a single-ticker control.
    min_trades_per_year = 0.0
    objective = "sharpe"   # PF is blind to sizing edges — see metrics.score()
    param_space = {
        "lookback": [10, 20, 40, 60],       # bars of realised vol
        "target": [0.05, 0.08, 0.10, 0.15],  # annualised vol target; low enough
        #                                      that the CAP does not swallow the scaling
    }

    def simulate(self, data: pd.DataFrame, lookback: int, target: float) -> SimResult:
        close = data["close"]
        logret = np.log(close).diff()
        # Trailing realised vol known at bar i — no future information.
        vol = logret.rolling(lookback, min_periods=lookback).std() * np.sqrt(252.0)
        # copy=True: to_numpy() can hand back a read-only view of the Series buffer.
        pos = (target / vol).clip(upper=CAP).to_numpy(dtype=float, copy=True)
        pos[~np.isfinite(pos)] = 0.0
        return from_positions(data, pos)

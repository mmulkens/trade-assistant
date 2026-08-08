# ---------------------------------------------------------------------------
# trend.py — CALIBRATION STRATEGY: the framework's known-positive control
#
# "Hold while the close is above its own moving average, otherwise sit in cash."
#
# This exists to prove the framework can still SEE something.  Trend persistence
# is real serial dependence, and permutation destroys serial dependence — so if
# the machinery is sound, this strategy's real profit factor should sit out in the
# right tail of its permuted distribution.
#
# If this FAILS, the conclusion is not "trend following doesn't work"; it is that
# our null is destroying more than it should, or the engine has a bug.  A null
# that nothing can beat is worthless.
#
# min_trades is deliberately low (10): a long-horizon filter on 13 years of daily
# data legitimately produces only a few dozen round trips, and a guard tuned for
# a high-frequency pattern would disqualify the entire grid.  Set before looking.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np
import pandas as pd

from ..spec import SimResult, Strategy, from_positions


class TrendFilter(Strategy):
    name = "trend"
    warmup = 250            # longest SMA in the grid
    min_trades = 10
    min_trades_per_year = 0.0   # single-ticker study on ^GSPC — see volscale.py
    objective = "sharpe"
    param_space = {
        "sma": [50, 100, 150, 200, 250],
        # A band above the average suppresses whipsaw round trips when price
        # oscillates around the line; 0.0 is the plain crossover.
        "band": [0.0, 0.01, 0.02],
    }

    def simulate(self, data: pd.DataFrame, sma: int, band: float) -> SimResult:
        close = data["close"]
        line = close.rolling(sma, min_periods=sma).mean()
        # Decision on bar i uses only bar i's close and its own trailing average;
        # from_positions applies the one-bar shift that makes it tradeable.
        pos = (close > line * (1.0 + band)).to_numpy(dtype=float, copy=True)
        pos[~np.isfinite(line.to_numpy())] = 0.0
        return from_positions(data, pos)

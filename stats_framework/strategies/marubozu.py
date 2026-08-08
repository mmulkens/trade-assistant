# ---------------------------------------------------------------------------
# marubozu.py — CALIBRATION STRATEGY: the framework's known-negative control
#
# The pattern from walk_forward/sim_results/marubozu_macd_study_2026-08.md:
#   MACD line < 0, histogram red but rising, and a bullish Marubozu close.
# Entry is a buy-stop at the Marubozu's close, stop below its open, target at 2R.
#
# That study established the pattern has no edge (permutation p = 0.30-0.80 at
# every horizon; the bracket earned less than the same bracket on random dates and
# less than simply being long for the same days).  So this strategy SHOULD FAIL
# step 2 with p somewhere near 0.5.
#
# If it passes, the framework is manufacturing significance and must not be
# trusted with a real idea.
#
# FILL RULE.  A buy-stop that gaps through fills at the open, never at the wanted
# price — a fill rule may never hand you a better price than the bar offered.  On
# permuted data the bar after a Marubozu is a different bar, so fills and stops
# re-resolve naturally; that is exactly what we want the null to vary.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np
import pandas as pd

from signal_engine.indicators import macd

from ..spec import SimResult, Strategy, bracket

RR = 2.0        # reward:risk of the target, fixed — the study's premise


class MarubozuBracket(Strategy):
    name = "marubozu"
    warmup = 100            # MACD 12/26/9 needs ~50 bars to settle; 100 is safe
    min_trades = 30
    min_trades_per_year = 0.0   # calibration control on one ticker — see volscale.py
    param_space = {
        "body": [0.6, 0.7, 0.8, 0.9],       # body / range of the signal candle
        "timeout": [5, 10, 20],             # bars before giving up and exiting at close
        "stop_pct": [1.0, 3.0, 5.0],        # stop below the Marubozu's OPEN
    }

    def simulate(self, data: pd.DataFrame, body: float, timeout: int,
                 stop_pct: float) -> SimResult:
        o = data["open"].to_numpy(dtype=float)
        h = data["high"].to_numpy(dtype=float)
        c = data["close"].to_numpy(dtype=float)

        line, _, hist = macd(data["close"], 12, 26, 9)
        line = line.to_numpy()
        hist_v = hist.to_numpy()

        rng = (data["high"] - data["low"]).replace(0.0, np.nan).to_numpy()
        body_frac = (c - o) / rng

        hist_rising = np.zeros(len(c), dtype=bool)
        hist_rising[1:] = hist_v[1:] > hist_v[:-1]
        signal = (line < 0) & (hist_v < 0) & hist_rising & (c > o) & (body_frac >= body)
        signal = np.nan_to_num(signal, nan=False).astype(bool)
        signal[-1] = False                      # no next bar to fill against

        # Entry: buy-stop at the Marubozu close, live only if the next bar trades
        # up to it.  Gapped through -> pay the open.
        nxt_open = np.roll(o, -1)
        nxt_high = np.roll(h, -1)
        nxt_open[-1] = nxt_high[-1] = np.nan
        filled = nxt_high >= c
        entry = np.maximum(c, nxt_open)

        stop = o * (1.0 - stop_pct / 100.0)
        target = entry + RR * (entry - stop)

        return bracket(data, signal, entry, stop, target, timeout, fill_required=filled)

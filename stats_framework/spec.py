# ---------------------------------------------------------------------------
# spec.py — the strategy contract
#
# THE PRINCIPLE THIS FILE ENFORCES:
#
#     Everything that determines P&L must live inside the function that receives
#     the data.
#
# A permutation test is only meaningful if the permuted run re-derives the ENTIRE
# decision chain from the permuted bars.  So the signal rule, the order type, the
# fill logic, the stop, the target, the timeout and the position size all belong
# inside simulate().  Nothing may leak in from the real world.
#
# Held fixed OUTSIDE, identical for real and permuted runs: the parameter grid,
# the metric, the train/test boundary, and the cost model.
#
# WHY simulate() RETURNS A RETURN STREAM RATHER THAN SIGNALS.  A bracket strategy
# exits intraday at the stop price; a daily position series cannot express that.
# So the strategy is responsible for producing its own P&L stream and the engine
# only scores it.  Two helpers below cover the common cases so no strategy has to
# write that loop itself.
#
# ON MIXING CONVENTIONS.  `returns` may be a per-bar stream (position strategies)
# or a per-trade stream (bracket strategies).  That is safe because a strategy is
# only ever scored against PERMUTED VERSIONS OF ITSELF — never against another
# strategy — so the convention only has to be internally consistent.  Do not
# compare raw scores across strategies; compare their p-values.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Iterator, Sequence

import numpy as np
import pandas as pd


@dataclass
class SimResult:
    """One backtest's output.

    returns   — the P&L stream, as fractions (0.012 = +1.2%).  Per-bar or per-trade
                depending on the strategy; see the module note above.
    n_trades  — number of position entries.  Drives the min-trade guard, which
                stops the optimiser from crowning a 3-trade config with PF 8.
    exposure  — fraction of bars spent in the market, for reporting only.
    """
    returns: np.ndarray
    n_trades: int
    exposure: float = float("nan")


class Strategy:
    """Base class. Subclasses set the class attributes and implement simulate().

    warmup     — bars of real history the rules need before the first decision.
                 Also the permutation start: everything before it stays real so
                 indicators never initialise on synthetic garbage.
    min_trades — configs producing fewer are disqualified during optimisation.
                 Must be chosen BEFORE looking at results.
    """

    name: str = "unnamed"
    warmup: int = 250
    min_trades: int = 30
    # "pf" for discrete-trade strategies, "sharpe" for continuous exposure.
    # Profit factor is scale-invariant and therefore blind to sizing edges — see
    # metrics.score().  Declared per strategy because scores are only ever
    # compared against that strategy's own permutations.
    objective: str = "pf"
    param_space: dict[str, Sequence] = {}

    def simulate(self, data, **params) -> SimResult:
        raise NotImplementedError

    # -- grid -------------------------------------------------------------
    def grid(self) -> Iterator[dict]:
        """Every parameter combination, in a fixed deterministic order.

        The grid MUST be identical for the real run and every permutation — it is
        the search whose selection bias we are measuring.  Shrinking it for the
        permutations to save time would invalidate the whole comparison.
        """
        keys = list(self.param_space)
        for combo in product(*(self.param_space[k] for k in keys)):
            yield dict(zip(keys, combo))

    def grid_size(self) -> int:
        n = 1
        for v in self.param_space.values():
            n *= len(v)
        return n


# ---------------------------------------------------------------------------
# Helper 1 — position strategies (always exit on a bar close)
# ---------------------------------------------------------------------------

def from_positions(data: pd.DataFrame, position: np.ndarray) -> SimResult:
    """Score a 0/1 (or -1/0/1) exposure series.

    position[i] is the exposure to HOLD OVER BAR i+1, so it may only use data up
    to and including bar i.  The shift is applied here, once, rather than in every
    strategy — getting it wrong is the classic way to backtest look-ahead.
    """
    close = data["close"].to_numpy(dtype=float)
    bar_ret = np.zeros_like(close)
    bar_ret[1:] = close[1:] / close[:-1] - 1.0

    pos = np.asarray(position, dtype=float)
    held = np.roll(pos, 1)          # exposure decided on i applies to bar i+1
    held[0] = 0.0
    rets = held * bar_ret

    entries = int(np.sum((pos != 0) & (np.roll(pos, 1) == 0)))
    return SimResult(returns=rets, n_trades=entries, exposure=float((held != 0).mean()))


# ---------------------------------------------------------------------------
# Helper 2 — bracket strategies (stop / target / timeout, path dependent)
# ---------------------------------------------------------------------------

def bracket(data: pd.DataFrame, signal: np.ndarray, entry_px: np.ndarray,
            stop_px: np.ndarray, target_px: np.ndarray, timeout: int,
            fill_required: np.ndarray | None = None) -> SimResult:
    """Run a stop/target/timeout race for every signalled bar; return per-trade P&L.

    signal[i]  — True if bar i triggers an entry attempt.
    entry_px   — the price actually paid, per bar (already gap-adjusted by the
                 caller: a fill rule may NEVER hand you a better price than the bar
                 offered, so a buy-stop gapped through fills at the open).
    fill_required — optional bool per bar; False means the order never filled and
                 no trade is booked (e.g. price never traded up to the limit).

    Daily bars hide the intrabar sequence, so when one bar touches both barriers
    the STOP is taken.  That is the conservative reading and it must stay fixed
    across real and permuted runs.
    """
    o = data["open"].to_numpy(dtype=float)
    h = data["high"].to_numpy(dtype=float)
    l = data["low"].to_numpy(dtype=float)
    c = data["close"].to_numpy(dtype=float)
    n = len(c)

    idx = np.flatnonzero(signal)
    idx = idx[idx < n - timeout - 1]
    if fill_required is not None:
        idx = idx[fill_required[idx]]
    entry = entry_px[idx]
    stop = stop_px[idx]
    tgt = target_px[idx]
    ok = np.isfinite(entry) & np.isfinite(stop) & np.isfinite(tgt) & (entry > stop)
    idx, entry, stop, tgt = idx[ok], entry[ok], stop[ok], tgt[ok]

    if len(idx) == 0:
        return SimResult(returns=np.zeros(0), n_trades=0, exposure=0.0)

    exit_px = np.full(len(idx), np.nan)
    done = np.zeros(len(idx), dtype=bool)
    held = np.full(len(idx), float(timeout))
    for k in range(timeout):
        bar = idx + 1 + k
        o_, h_, l_ = o[bar], h[bar], l[bar]
        live = ~done
        gap = live & (o_ <= stop)                 # gapped through the stop
        exit_px[gap], done[gap], held[gap] = o_[gap], True, k + 1
        live = ~done
        hit = live & (l_ <= stop)                 # stop wins same-bar ties
        exit_px[hit], done[hit], held[hit] = stop[hit], True, k + 1
        live = ~done
        win = live & (h_ >= tgt)
        exit_px[win], done[win], held[win] = tgt[win], True, k + 1
    exit_px[~done] = c[idx[~done] + timeout]

    return SimResult(returns=exit_px / entry - 1.0, n_trades=len(idx),
                     exposure=float(held.sum() / n))

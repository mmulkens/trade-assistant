# ---------------------------------------------------------------------------
# vcp_compression.py — the structure/volume compression subset of Strategy C
#
# THE HYPOTHESIS: the four VCP compression gates carry information about forward
# returns.  Not "does Strategy C make money" — that has been asked before and the
# answer was no — but the narrower, cleaner question of whether these specific
# filters select better-than-random entries.
#
# Four gates, four tunable thresholds:
#   structure_compression  terminal range / base range      <= sc_max
#   terminal_range_pct     terminal range as % of price     <= tr_max
#   down_vol_share         volume share on down-close days  <= dv_max
#   pivot_dryup_ratio      recent volume / baseline volume  <= pd_max
#
# WINDOWS ARE FIXED, NOT TUNED.  The hypothesis is "compression predicts", not
# "precisely 5 bars inside precisely 20".  Every freed parameter is a genuinely
# new search direction that lifts the step-2 null, and each one also forces a full
# indicator recompute inside the permutation loop (the indicator cache is useless
# there — every permutation is a new price series).  Windows use the current
# config.yaml values.
#
# EXIT (fixed, not tuned — it must not become a fifth search dimension):
#   entry   marketable limit at the signal bar's close, filled only if the next
#           bar trades down to it, at min(limit, next open)
#   stop    signal close * (1 - 1.5 * tr_max / 100)
#   target  signal close + 3R,  R = signal close - stop
#   timeout 60 bars, exit at the close
#
# Note the fill rule is "next low <= limit", not "limit inside next bar's range".
# A limit order cannot decline a gap-down fill: if the market opens below your
# limit you are filled at the open.  Modelling those as no-trades would quietly
# hand the strategy a free option to skip entries into weakness.
#
# RANGES were fixed BEFORE looking at any result, and deliberately span wider than
# the current tuned config values (0.33 / 7.0 / 0.33 / 0.70) rather than sitting
# tightly around them — those values were themselves tuned on this data in earlier
# sessions, and a grid centred on a previously found peak carries an advantage the
# permutations cannot reproduce.
# ---------------------------------------------------------------------------

from __future__ import annotations

import numpy as np
import pandas as pd

from ..spec import SimResult, Strategy

SC_GRID = np.round(np.arange(0.20, 0.5001, 0.025), 4)     # 13
TR_GRID = np.round(np.arange(3.0, 8.001, 1.0), 4)         # 6
DV_GRID = np.round(np.arange(0.25, 0.4501, 0.025), 4)     # 9
PD_GRID = np.round(np.arange(0.60, 0.8001, 0.05), 4)      # 5


class VCPCompression(Strategy):
    name = "vcp_compression"
    warmup = 250
    min_trades = 100          # generic floor for a stable profit factor; fixed up front
    objective = "pf"          # discrete trades, each a win or a loss

    # Fixed windows (config.yaml values)
    SHORT_BARS = 5
    LONG_BARS = 20
    DOWN_VOL_BARS = 20
    DRYUP_BARS = 4
    DRYUP_BASELINE_BARS = 20
    # Fixed exit
    TIMEOUT = 60
    STOP_MULT = 1.5
    RR = 3.0

    param_space = {
        "sc_max": SC_GRID.tolist(),
        "tr_max": TR_GRID.tolist(),
        "dv_max": DV_GRID.tolist(),
        "pd_max": PD_GRID.tolist(),
    }

    # -- data preparation --------------------------------------------------
    def _matrices(self, data) -> dict[str, np.ndarray]:
        """Stack a panel into (dates x tickers) matrices.

        Rolling indicators run column-wise on a DataFrame, so the whole panel is
        computed in one pass instead of once per ticker.
        """
        if isinstance(data, pd.DataFrame):
            frames = {"_": data}
        elif isinstance(data, dict):
            frames = data
        else:
            frames = {str(i): f for i, f in enumerate(data)}
        return {k: pd.DataFrame({t: f[k] for t, f in frames.items()})
                for k in ("open", "high", "low", "close", "volume")}

    def _indicators(self, M):
        H, L, C, V = M["high"], M["low"], M["close"], M["volume"]
        term = H.rolling(self.SHORT_BARS).max() - L.rolling(self.SHORT_BARS).min()
        base = (H.rolling(self.LONG_BARS).max()
                - L.rolling(self.LONG_BARS).min()).replace(0, np.nan)
        sc = (term / base).to_numpy()
        tr = (term / C).to_numpy() * 100.0
        down = V.where(C < C.shift(1), 0.0)
        dvs = (down.rolling(self.DOWN_VOL_BARS).sum()
               / V.rolling(self.DOWN_VOL_BARS).sum().replace(0, np.nan)).to_numpy()
        pdr = (V.rolling(self.DRYUP_BARS).mean()
               / V.rolling(self.DRYUP_BASELINE_BARS).mean().replace(0, np.nan)).to_numpy()
        return sc, tr, dvs, pdr

    def _prepare(self, data):
        M = self._matrices(data)
        sc, tr, dvs, pdr = self._indicators(M)
        return {"sc": sc, "tr": tr, "dvs": dvs, "pdr": pdr,
                "O": M["open"].to_numpy(), "H": M["high"].to_numpy(),
                "L": M["low"].to_numpy(), "C": M["close"].to_numpy(),
                "n": len(M["close"])}

    # -- the trade simulation shared by both paths -------------------------
    def _trades(self, P, ii, jj, tr_max) -> np.ndarray:
        """Per-trade fractional P&L for signals at (ii, jj) under one tr_max."""
        O, H, L, C = P["O"], P["H"], P["L"], P["C"]
        limit = C[ii, jj]
        stop = limit * (1.0 - self.STOP_MULT * tr_max / 100.0)
        target = limit + self.RR * (limit - stop)

        # Fill: the next bar must trade down to the limit; a gap-down below it
        # fills at the open, which is a better price but cannot be declined.
        nxt = ii + 1
        filled = L[nxt, jj] <= limit
        entry = np.minimum(limit, O[nxt, jj])
        ok = filled & np.isfinite(entry)
        ii, jj, entry, stop, target = ii[ok], jj[ok], entry[ok], stop[ok], target[ok]
        if len(ii) == 0:
            return np.zeros(0)

        exit_px = np.full(len(ii), np.nan)
        done = np.zeros(len(ii), dtype=bool)
        for k in range(self.TIMEOUT):
            bar = nxt[ok] + k
            lo, hi = L[bar, jj], H[bar, jj]
            live = ~done
            s = live & (lo <= stop)          # stop wins same-bar ties
            exit_px[s], done[s] = stop[s], True
            live = ~done
            w = live & (hi >= target)
            exit_px[w], done[w] = target[w], True
        tail = ~done
        exit_px[tail] = C[nxt[ok][tail] + self.TIMEOUT - 1, jj[tail]]
        return exit_px / entry - 1.0

    def _candidates(self, P, sc_max, tr_max, dv_max, pd_max):
        sig = ((P["sc"] <= sc_max) & (P["tr"] <= tr_max)
               & (P["dvs"] <= dv_max) & (P["pdr"] <= pd_max))
        ii, jj = np.where(np.nan_to_num(sig, nan=False))
        keep = (ii >= self.warmup) & (ii < P["n"] - self.TIMEOUT - 2)
        return ii[keep], jj[keep]

    # -- generic path (reference implementation) ---------------------------
    def simulate(self, data, sc_max, tr_max, dv_max, pd_max) -> SimResult:
        P = data if isinstance(data, dict) and "sc" in data else self._prepare(data)
        ii, jj = self._candidates(P, sc_max, tr_max, dv_max, pd_max)
        r = self._trades(P, ii, jj, tr_max)
        return SimResult(returns=r, n_trades=len(r), exposure=float("nan"),
                         sequential=False)

    # -- fast path ---------------------------------------------------------
    def simulate_grid(self, data):
        """Score all 3510 configurations at once.

        Two properties of this strategy make the naive loop wasteful:

        1. Only `tr_max` touches the exit geometry (it sets the stop).  The other
           three thresholds decide only WHICH bars signal, never what a trade from
           a given bar earns.  So there are 6 distinct trade-outcome sets, not 3510.

        2. Selection is monotone: a looser threshold's trade set always contains a
           tighter one's.  So bin every candidate bar by the tightest slot that
           still admits it, accumulate (winnings, losses, count) per bin, and take a
           cumulative sum along each of the three remaining axes.  Cell (a,b,c) then
           holds exactly configuration (a,b,c)'s totals.

        Exact, not approximate — verify_against_naive() proves it.
        """
        P = self._prepare(data)
        shape = (len(SC_GRID), len(DV_GRID), len(PD_GRID))

        # Superset: every bar admitted by the loosest setting of all four gates.
        sup_i, sup_j = self._candidates(P, SC_GRID[-1], TR_GRID[-1],
                                        DV_GRID[-1], PD_GRID[-1])
        if len(sup_i) == 0:
            for params in self.grid():
                yield params, SimResult(returns=np.zeros(0), n_trades=0)
            return

        # bin = first grid slot whose threshold admits this bar (value <= grid[bin]),
        # which is exactly what searchsorted(..., 'left') returns.
        b_sc = np.searchsorted(SC_GRID, P["sc"][sup_i, sup_j], side="left")
        b_dv = np.searchsorted(DV_GRID, P["dvs"][sup_i, sup_j], side="left")
        b_pd = np.searchsorted(PD_GRID, P["pdr"][sup_i, sup_j], side="left")
        tr_val = P["tr"][sup_i, sup_j]

        for tr_max in TR_GRID:
            m = tr_val <= tr_max
            pos = np.zeros(shape)
            neg = np.zeros(shape)
            cnt = np.zeros(shape)
            if m.any():
                # _trades drops unfilled orders, so bins must be filtered the same way.
                ii, jj = sup_i[m], sup_j[m]
                limit = P["C"][ii, jj]
                filled = P["L"][ii + 1, jj] <= limit
                r = self._trades(P, ii, jj, tr_max)
                idx = (b_sc[m][filled], b_dv[m][filled], b_pd[m][filled])
                np.add.at(pos, idx, np.clip(r, 0, None))
                np.add.at(neg, idx, np.clip(-r, 0, None))
                np.add.at(cnt, idx, 1.0)
                for ax in range(3):
                    pos, neg, cnt = pos.cumsum(ax), neg.cumsum(ax), cnt.cumsum(ax)

            for a, sc_max in enumerate(SC_GRID):
                for b, dv_max in enumerate(DV_GRID):
                    for c, pd_max in enumerate(PD_GRID):
                        n = int(cnt[a, b, c])
                        # Reconstruct only what the metric needs: profit factor and
                        # the trade count.  Carrying the full return vector per cell
                        # would undo the whole point of pre-aggregating.
                        yield ({"sc_max": float(sc_max), "tr_max": float(tr_max),
                                "dv_max": float(dv_max), "pd_max": float(pd_max)},
                               _AggResult(pos[a, b, c], neg[a, b, c], n))


class _AggResult(SimResult):
    """A SimResult whose profit factor comes from pre-aggregated sums.

    metrics.profit_factor() works on a return vector; here the gross winnings and
    losses are already known, so a two-element stand-in reproduces the same ratio
    exactly without materialising thousands of trades per cell.
    """

    def __init__(self, gross_win: float, gross_loss: float, n: int):
        super().__init__(returns=np.array([gross_win, -gross_loss]), n_trades=n,
                         exposure=float("nan"), aggregated=True)


def verify_against_naive(data, n_check: int = 8, seed: int = 0) -> list[str]:
    """Prove the fast path equals the generic loop. Returns a list of failures."""
    s = VCPCompression()
    fast = {(p["sc_max"], p["tr_max"], p["dv_max"], p["pd_max"]): r
            for p, r in s.simulate_grid(data)}
    P = s._prepare(data)
    rng = np.random.default_rng(seed)
    from ..metrics import profit_factor

    probes = [(SC_GRID[0], TR_GRID[0], DV_GRID[0], PD_GRID[0]),
              (SC_GRID[-1], TR_GRID[-1], DV_GRID[-1], PD_GRID[-1])]
    while len(probes) < n_check:
        probes.append((rng.choice(SC_GRID), rng.choice(TR_GRID),
                       rng.choice(DV_GRID), rng.choice(PD_GRID)))

    fails = []
    for sc_max, tr_max, dv_max, pd_max in probes:
        ref = s.simulate(P, sc_max=sc_max, tr_max=tr_max, dv_max=dv_max, pd_max=pd_max)
        got = fast[(float(sc_max), float(tr_max), float(dv_max), float(pd_max))]
        if got.n_trades != ref.n_trades or abs(
                profit_factor(got.returns) - profit_factor(ref.returns)) > 1e-9:
            fails.append(f"sc={sc_max} tr={tr_max} dv={dv_max} pd={pd_max}: "
                         f"naive PF {profit_factor(ref.returns):.6f} n={ref.n_trades} "
                         f"vs fast PF {profit_factor(got.returns):.6f} n={got.n_trades}")
    return fails

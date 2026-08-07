"""
momentum_pit.py — The payoff: momentum "selection edge" on a POINT-IN-TIME (PIT) S&P 500
universe vs the survivor-only ("biased") universe, on identical machinery, 2013-2022.
See sandbox/README.md (Result section) for the interpretation.

The PIT reconstruction itself now lives in pit_common.build_pit() (shared + snapshotted);
this script only runs the two-universe K-ladder on top of it.

Run from the repo root:  python sandbox/momentum_pit.py
"""

import os
import sys

import numpy as np
import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pit_common as pit  # noqa: E402

KS = [500, 200, 100, 50, 20]
N = 10
LOOKBACK = 126          # 2Q
SKIP = 5                # skip the most recent week
REB = 21                # monthly


def cagr(daily_ret: pd.Series, cal: pd.DatetimeIndex) -> float:
    dr = daily_ret.reindex(cal).fillna(0.0)
    return ((1 + dr).prod() ** (1 / (len(cal) / 252)) - 1) * 100


def run_universe(P, DV, ret, p_ge5, regime_ok, cal, tob, mask, K):
    """One momentum backtest. `mask` = daily bool frame (cal x cols) of index membership,
    or None for the biased (all-member) universe. Returns (momentum CAGR, EW-of-universe CAGR)."""
    advol = DV.rolling(252, min_periods=150).mean()
    rb = list(range(0, len(cal), REB))
    eq = 1.0
    held: list[str] = []
    for a in range(len(rb) - 1):
        d0, d1 = cal[rb[a]], cal[rb[a + 1]]
        if not bool(regime_ok.loc[d0]):
            if held:
                eq *= (1 - 2 * tob)
                held = []
            continue
        advol_row = advol.loc[d0].copy()
        if mask is not None:
            advol_row = advol_row.where(mask.loc[d0])
        krank = advol_row.rank(ascending=False)
        r0, p0, p1 = ret.loc[d0], P.loc[d0], P.loc[d1]
        elig = (krank <= K) & r0.notna() & p1.notna() & p_ge5.loc[d0]
        sel = r0[elig].sort_values(ascending=False).index[:N].tolist()
        r = (p1[sel] / p0[sel] - 1).mean() if sel else 0.0
        turnover = len(set(sel) ^ set(held)) / max(len(set(sel)) + len(held), 1) if (sel or held) else 0
        eq *= (1 + r - turnover * 2 * tob)
        held = sel
    mom_cagr = (eq ** (1 / (len(cal) / 252)) - 1) * 100

    dret = (P / P.shift(1) - 1).clip(-0.5, 0.5)
    if mask is not None:
        m = mask.shift(1).reindex(cal).fillna(False)
        ew_daily = (dret * m).sum(axis=1) / m.sum(axis=1).replace(0, np.nan)
    else:
        ew_daily = dret.mean(axis=1)
    return mom_cagr, cagr(ew_daily, cal)


def main() -> None:
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    tob = cfg["costs"]["tob_pct"] / 100.0
    d = pit.build_pit(cfg)

    ret = d.P.shift(SKIP) / d.P.shift(LOOKBACK) - 1
    p_ge5 = d.P >= 5

    print(f"universe: survivors {len(d.surv_cols)}  |  PIT names {len(d.have)} "
          f"(= {len(d.have) - len(d.surv_cols):+d} vs survivors, the recovered fallen angels)")
    print(f"bias 3 residual gap: {d.n_gap} delisted spells unsourceable (Yahoo purge) "
          f"-> still absent from the 'clean' universe")
    print(f"window {d.cal[0].date()}..{d.cal[-1].date()}  ^GSPC CAGR {d.gspc_cagr:+.1f}%\n")
    print(f"{'K':>5} | {'BIASED (survivor-only)':^34} | {'CLEAN (point-in-time)':^34}")
    print(f"{'':>5} | {'mom':>8}{'EW':>8}{'xEW':>8}{'xGSPC':>8} | {'mom':>8}{'EW':>8}{'xEW':>8}{'xGSPC':>8}")
    print("-" * 82)
    rows = []
    for K in KS:
        bm, bew = run_universe(d.P[d.surv_cols], d.DV[d.surv_cols], ret[d.surv_cols],
                               p_ge5[d.surv_cols], d.regime_ok, d.cal, tob, None, K)
        cm, cew = run_universe(d.P[d.have], d.DV[d.have], ret[d.have], p_ge5[d.have],
                               d.regime_ok, d.cal, tob, d.mask, K)
        rows.append(dict(K=K, biased_mom=bm, biased_ew=bew, biased_xEW=bm - bew,
                         biased_xGSPC=bm - d.gspc_cagr, clean_mom=cm, clean_ew=cew,
                         clean_xEW=cm - cew, clean_xGSPC=cm - d.gspc_cagr))
        print(f"{K:>5} | {bm:>8.1f}{bew:>8.1f}{bm - bew:>8.1f}{bm - d.gspc_cagr:>8.1f} | "
              f"{cm:>8.1f}{cew:>8.1f}{cm - cew:>8.1f}{cm - d.gspc_cagr:>8.1f}")

    pd.DataFrame(rows).to_csv(os.path.join(pit.OUT, "momentum_pit_results.csv"), index=False)
    print("\nxEW = momentum CAGR minus equal-weight of its OWN universe = the selection edge.")
    print("If CLEAN xEW is flat near zero down the K-ladder, the edge was survivorship.")
    print("wrote: sandbox/out/momentum_pit_results.csv")


if __name__ == "__main__":
    main()

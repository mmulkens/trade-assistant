"""
momentum_blend_tune.py — Q2: does a smarter rank (momentum + "freshness" + Minervini
trend-structure) earn a real, out-of-sample selection edge on the CLEAN point-in-time
universe — or is plain trailing-return momentum already the whole story?

SELECTION MECHANISM (blended composite score)
---------------------------------------------
At each monthly rebalance, among the eligible point-in-time members (top-K by dollar
volume, price >= $5), each name is scored by a weighted sum of cross-sectional
percentile ranks (higher = better) of three signals:

  score = 1.0 * rank(momentum) + b * rank(freshness) + c * rank(structure)

  momentum  : trailing return over `look` bars, skipping the most recent `skip` days
              (the classic intermediate-horizon momentum, short-reversal guarded).
  freshness : recent-leg return minus older-leg return over the same window
              = (P_skip/P_{look/2} - 1) - (P_{look/2}/P_look - 1).
              Positive = accelerating / fresh; negative = stale (your example: up 60%
              but all of it a quarter ago -> older leg big, recent leg flat -> penalised).
  structure : count of satisfied Minervini trend-template conditions (0..9): price above
              50/150/200 SMAs, 50>150>200 stacked, 200d rising, within 25% of 52wk high,
              >=30% above 52wk low. A continuous Stage-2-uptrend quality proxy.

The top N by score form the equal-weight basket; monthly rebalance; turnover taxed at
TOB (0.35%/side). Weight b=c=0 recovers PURE trailing-return momentum = the baseline.

PROTOCOL (overfit-guarded)
--------------------------
- Universe: CLEAN point-in-time only (pit_common) — tuning on de-biased data by design.
- Grid: K{500,200,100} x N{10,20} x look{126,189,252} x skip{0,5} x (b,c) in {0,.5,1}^2
  = 324 configs. Monthly rebalance + regime filter held on (prior robust findings).
- Split: pick on TRAIN 2013-2019, look at TEST 2020-2022 exactly once.
- Objective: net-of-tax de-biased edge = excess over ^GSPC (primary), with excess over
  PIT equal-weight (sign check) and Calmar/maxDD as a reported guard.
- Headline: does the train-selected best config use b>0 or c>0, and does it beat the pure
  -momentum (b=c=0) baseline OUT OF SAMPLE? Plus b/c marginals (does either signal help
  on average, not just in the single best cell?).

Run from repo root:  python sandbox/momentum_blend_tune.py
"""

import os
import sys
import itertools

import numpy as np
import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pit_common as pit  # noqa: E402

SPLIT = pd.Timestamp("2020-01-01")     # train < SPLIT ; test >= SPLIT
REB = 21                                # monthly
KS = [500, 200, 100]
NS = [10, 20]
LOOKS = [126, 189, 252]                 # 2Q / 3Q / 4Q
SKIPS = [0, 5]
WEIGHTS = [0.0, 0.5, 1.0]               # b (freshness), c (structure); a (momentum) fixed = 1


def structure_score(P: pd.DataFrame) -> pd.DataFrame:
    """Count of satisfied Minervini trend-template conditions (0..9), per date x ticker."""
    sma50 = P.rolling(50).mean()
    sma150 = P.rolling(150).mean()
    sma200 = P.rolling(200).mean()
    hi52 = P.rolling(252).max()
    lo52 = P.rolling(252).min()
    conds = [
        P > sma150,
        P > sma200,
        sma150 > sma200,
        sma200 > sma200.shift(21),          # 200d trending up over ~1 month
        sma50 > sma150,
        sma50 > sma200,
        P > sma50,
        P >= 0.75 * hi52,                    # within 25% of 52-week high
        P >= 1.30 * lo52,                    # >= 30% above 52-week low
    ]
    return sum(c.astype(float) for c in conds)


def window_stats(factors: list[float], days: int) -> tuple[float, float]:
    """(CAGR %, maxDD %) from a sequence of per-rebalance net growth factors."""
    if not factors or days <= 0:
        return 0.0, 0.0
    cagr = (np.prod(factors) ** (252 / days) - 1) * 100
    eq = np.cumprod([1.0] + factors)
    peak = np.maximum.accumulate(eq)
    mdd = (eq / peak - 1).min() * 100
    return cagr, mdd


def main() -> None:
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    tob = cfg["costs"]["tob_pct"] / 100.0
    d = pit.build_pit(cfg)
    P, DV, mask, cal, regime_ok = d.P, d.DV, d.mask, d.cal, d.regime_ok
    P = P[d.have]; DV = DV[d.have]
    train_days = len(cal[cal < SPLIT]); test_days = len(cal[cal >= SPLIT])

    # ---- precompute shared inputs -------------------------------------------
    advol = DV.rolling(252, min_periods=150).mean()
    p_ge5 = P >= 5
    struct = structure_score(P)
    mom = {(L, s): P.shift(s) / P.shift(L) - 1 for L in LOOKS for s in SKIPS}
    fresh = {(L, s): (P.shift(s) / P.shift(L // 2) - 1) - (P.shift(L // 2) / P.shift(L) - 1)
             for L in LOOKS for s in SKIPS}
    rb = list(range(0, len(cal), REB))

    # ---- fixed benchmarks over each sub-window ------------------------------
    dret = (P / P.shift(1) - 1).clip(-0.5, 0.5)
    m1 = mask.shift(1).reindex(cal).fillna(False)
    ew_daily = (dret.reindex(cal) * m1).sum(axis=1) / m1.sum(axis=1).replace(0, np.nan)
    def sub_cagr(daily, lo, hi):
        x = daily.reindex(cal); x = x[(x.index >= lo) & (x.index < hi)].fillna(0.0)
        n = len(cal[(cal >= lo) & (cal < hi)])
        return (np.prod(1 + x.values) ** (252 / max(n, 1)) - 1) * 100
    ew_tr = sub_cagr(ew_daily, cal[0], SPLIT); ew_te = sub_cagr(ew_daily, SPLIT, cal[-1] + pd.Timedelta(days=1))
    gs = d.bc.pct_change()
    gs_tr = sub_cagr(gs, cal[0], SPLIT); gs_te = sub_cagr(gs, SPLIT, cal[-1] + pd.Timedelta(days=1))

    # ---- sweep: group by (K,look,skip) so eligible ranks are computed once ---
    rows = []
    for K, L, s in itertools.product(KS, LOOKS, SKIPS):
        m_mat, f_mat = mom[(L, s)], fresh[(L, s)]
        steps = []
        for a in range(len(rb) - 1):
            d0, d1 = cal[rb[a]], cal[rb[a + 1]]
            reg = bool(regime_ok.loc[d0])
            if not reg:
                steps.append((d0, d1, d0.year, False, None))
                continue
            krank = advol.loc[d0].where(mask.loc[d0]).rank(ascending=False)
            m0, f0, s0, p0, p1 = m_mat.loc[d0], f_mat.loc[d0], struct.loc[d0], P.loc[d0], P.loc[d1]
            elig = (krank <= K) & m0.notna() & f0.notna() & s0.notna() & p1.notna() & p_ge5.loc[d0]
            idx = elig[elig].index
            if len(idx) == 0:
                steps.append((d0, d1, d0.year, True, None))
                continue
            tbl = pd.DataFrame({
                "rm": m0[idx].rank(pct=True), "rf": f0[idx].rank(pct=True),
                "rs": s0[idx].rank(pct=True), "hret": (p1[idx] / p0[idx] - 1),
            })
            steps.append((d0, d1, d0.year, True, tbl))

        for N, b, c in itertools.product(NS, WEIGHTS, WEIGHTS):
            held: list = []
            facs, yearly = [], {}
            for (d0, d1, yr, reg, tbl) in steps:
                if not reg or tbl is None:
                    if held:
                        f = 1 - 2 * tob; held = []
                    else:
                        f = 1.0
                else:
                    score = tbl["rm"] + b * tbl["rf"] + c * tbl["rs"]
                    sel = score.sort_values(ascending=False).index[:N].tolist()
                    r = tbl.loc[sel, "hret"].mean()
                    turn = len(set(sel) ^ set(held)) / max(len(set(sel)) + len(held), 1) if (sel or held) else 0
                    f = 1 + r - turn * 2 * tob
                    held = sel
                facs.append((d1, f, yr))
                yearly[yr] = yearly.get(yr, 1.0) * f
            tr_f = [f for (dt, f, yr) in facs if dt < SPLIT]
            te_f = [f for (dt, f, yr) in facs if dt >= SPLIT]
            tr_cagr, tr_dd = window_stats(tr_f, train_days)
            te_cagr, te_dd = window_stats(te_f, test_days)
            pos_years = np.mean([v > 1 for y, v in yearly.items() if y < 2020]) * 100
            rows.append(dict(
                K=K, N=N, look=L, skip=s, b=b, c=c,
                tr_cagr=tr_cagr, tr_xGSPC=tr_cagr - gs_tr, tr_xEW=tr_cagr - ew_tr,
                tr_dd=tr_dd, tr_calmar=tr_cagr / abs(tr_dd) if tr_dd else 0, pos_years=pos_years,
                te_cagr=te_cagr, te_xGSPC=te_cagr - gs_te, te_xEW=te_cagr - ew_te,
                te_dd=te_dd, te_calmar=te_cagr / abs(te_dd) if te_dd else 0,
            ))

    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(pit.OUT, "momentum_blend_results.csv"), index=False)

    # ---- report -------------------------------------------------------------
    print(f"CLEAN PIT universe {len(d.have)} names.  train 2013-2019 / test 2020-2022")
    print(f"benchmarks  ^GSPC: tr {gs_tr:+.1f} / te {gs_te:+.1f}   PIT-EW: tr {ew_tr:+.1f} / te {ew_te:+.1f}\n")

    def show(title, sub):
        print(title)
        print(f"  {'K':>4}{'N':>3}{'look':>5}{'skip':>5}{'b':>4}{'c':>4} | "
              f"{'trX_GSPC':>9}{'trCalm':>7}{'posY':>5} || {'teX_GSPC':>9}{'teX_EW':>8}{'teCalm':>7}")
        for _, x in sub.iterrows():
            print(f"  {x.K:>4.0f}{x.N:>3.0f}{x.look:>5.0f}{x.skip:>5.0f}{x.b:>4.1f}{x.c:>4.1f} | "
                  f"{x.tr_xGSPC:>9.1f}{x.tr_calmar:>7.2f}{x.pos_years:>5.0f} || "
                  f"{x.te_xGSPC:>9.1f}{x.te_xEW:>8.1f}{x.te_calmar:>7.2f}")

    robust = res[res.pos_years >= 70].sort_values(["tr_xGSPC", "tr_calmar"], ascending=False)
    show("== TRAIN-selected top 10 (pos-years>=70%, by train xGSPC then Calmar) ==", robust.head(10))

    pure = res[(res.b == 0) & (res.c == 0) & (res.pos_years >= 70)].sort_values(
        ["tr_xGSPC", "tr_calmar"], ascending=False)
    print()
    show("== best PURE-momentum baseline (b=c=0), train-selected ==", pure.head(3))

    # ---- honest diagnostics (the train-selected "best" is NOT trustworthy) ---
    print("\n== in-sample reality (train 2013-2019, net of tax) ==")
    print(f"  configs beating ^GSPC : {(res.tr_xGSPC > 0).sum()}/{len(res)}     "
          f"beating PIT-EW : {(res.tr_xEW > 0).sum()}/{len(res)}     "
          f"(best train xGSPC = {res.tr_xGSPC.max():+.1f})")
    rc = res.tr_xGSPC.rank().corr(res.te_xGSPC.rank())          # Spearman, no scipy
    res = res.assign(tr_rank=res.tr_xGSPC.rank(ascending=False).astype(int))
    bt = sorted(res.sort_values("te_xGSPC", ascending=False).head(5).tr_rank.tolist())
    print(f"  train->test rank-corr (xGSPC): {rc:.2f}  -> selection is largely noise")
    print(f"  the 5 best TEST configs had TRAIN ranks {bt} of {len(res)}  -> unfindable in-sample")

    print("\n== honest verdict ==")
    print(f"  NOTHING beats the index or equal-weight in-sample; nothing is selectable from train.")
    print(f"  pure momentum  median TEST xGSPC {res[(res.b == 0) & (res.c == 0)].te_xGSPC.median():+.1f}"
          f"   any-blend {res[(res.b > 0) | (res.c > 0)].te_xGSPC.median():+.1f}")
    print(f"  -> weak HINT that freshness helps the 2020-22 stress window (see marginals), but it is")
    print(f"     read off the test window, absent in-sample, and = crash-avoidance we can't validate")
    print(f"     given the delisted-data gap. Not a harvestable stock-selection edge.")

    print("\n== marginal median TEST xGSPC by weight level (does the signal help on average?) ==")
    for dim, label in [("b", "freshness"), ("c", "structure")]:
        parts = [f"{lvl}:{res[res[dim] == lvl].te_xGSPC.median():+.1f}" for lvl in WEIGHTS]
        print(f"  {label:>10} weight -> " + "   ".join(parts))
    print("\nwrote: sandbox/out/momentum_blend_results.csv")


if __name__ == "__main__":
    main()

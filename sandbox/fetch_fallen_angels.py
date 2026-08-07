"""
fetch_fallen_angels.py — Source price data for the fallen-angel spells (bias ②/③)
that parse_membership.py flagged as `to_fetch`, writing them to a SIDE cache so the
production ./cache (fingerprinted to today's lists + the indicator cache) stays clean.

WHAT IT DOES
------------
For each `to_fetch` spell we don't yet have locally:
  1. Build candidate symbols = every historical ticker variant in the file, PLUS a
     dual-class retry (e.g. BRK -> BRK-B, BF -> BF-B) because Yahoo lists share
     classes with a -A/-B suffix that the CRSP ticker strings drop.
  2. Fetch each candidate from Yahoo (reusing the project's YFinanceProvider, which
     handles the Windows cert bundle + Chrome impersonation to dodge rate limits).
  3. Score each by COVERAGE of the spell's in-window membership period
     [max(Start, 2013-01-01), min(End, 2022-12-30)]: returned trading-day bars /
     expected weekdays. Coverage simultaneously rejects the two failure modes:
       - dead names (bias ③)          -> ~0 bars in window -> fail
       - ticker reuse (wrong company) -> data in the wrong era -> low overlap -> fail
  4. Keep the best-covering candidate (>= COV_MIN); save to sandbox/cache_delisted/
     under that symbol so momentum_pit.py can load it with the same cache contract.

The names that FAIL coverage are the residual bias-③ hole (delisted-to-zero, or
acquired with no surviving series). We report them but do not chase them here — that
was the agreed deferral: reconstruct ①+② cleanly first, quantify ③ as a known gap.

OUTPUTS
-------
  sandbox/cache_delisted/<SYM>.parquet   — fetched OHLCV, one file per recovered name
  sandbox/out/fetch_coverage.csv         — per-spell outcome (symbol used, coverage, ok)

Run from the repo root:  python sandbox/fetch_fallen_angels.py
"""

import os
import sys
import time
from datetime import date

import numpy as np
import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)  # so `data_fetcher` imports resolve regardless of launch dir

from data_fetcher import cache as cache_store           # noqa: E402
from data_fetcher.providers import YFinanceProvider     # noqa: E402

OUT = os.path.join(HERE, "out")
SIDE_CACHE = os.path.join(HERE, "cache_delisted")
os.makedirs(SIDE_CACHE, exist_ok=True)

WIN_START = pd.Timestamp("2013-01-01")
WIN_END = pd.Timestamp("2022-12-30")
COV_MIN = 0.50          # min (bars-in-window / expected-weekdays) to accept a candidate
WARMUP_DAYS = 400       # fetch this many calendar days before the spell start (252d vol warmup)


def coverage(df: pd.DataFrame, a: pd.Timestamp, b: pd.Timestamp) -> float:
    """Fraction of the [a,b] membership window actually covered by returned bars.

    Denominator = weekday count in [a,b] (≈260/yr); real daily data yields ~0.9+
    (holidays trim ~9/yr), wrong-era or empty data yields ~0. A clean separator.
    """
    if df is None or df.empty or b <= a:
        return 0.0
    inwin = df.loc[(df.index >= a) & (df.index <= b)]
    expected = np.busday_count(a.date(), b.date())
    return len(inwin) / max(expected, 1)


def candidate_symbols(variants: list[str]) -> list[str]:
    """All ticker variants, plus dual-class -B/-A retries, de-duplicated in order."""
    cands: list[str] = []
    for v in variants:
        for s in (v, f"{v}-B", f"{v}-A"):
            if s not in cands:
                cands.append(s)
    return cands


def main() -> None:
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    to_fetch = pd.read_csv(os.path.join(OUT, "to_fetch.csv"))
    provider = YFinanceProvider()

    rows = []
    n = len(to_fetch)
    for i, r in to_fetch.iterrows():
        variants = str(r["variants"]).split("|")
        start = pd.Timestamp(r["start"])
        end = pd.Timestamp(r["end"])
        win_a = max(start, WIN_START)
        win_b = min(end, WIN_END)
        fetch_start = max(start - pd.Timedelta(days=WARMUP_DAYS), pd.Timestamp("2011-06-01"))
        fetch_end = min(end, WIN_END) + pd.Timedelta(days=7)

        best_sym, best_cov, best_df = "", 0.0, None
        for sym in candidate_symbols(variants):
            # skip a candidate we already recovered on a previous run
            cached = cache_store.load(sym, SIDE_CACHE)
            if cached is not None:
                cov = coverage(cached, win_a, win_b)
                if cov > best_cov:
                    best_sym, best_cov, best_df = sym, cov, None  # already on disk
                if cov >= COV_MIN:
                    break
                continue
            try:
                df = provider.fetch(sym, fetch_start.date(), fetch_end.date())
            except Exception:
                df = None
            time.sleep(0.15)  # gentle pacing between Yahoo calls
            cov = coverage(df, win_a, win_b)
            if cov > best_cov:
                best_sym, best_cov, best_df = sym, cov, df
            if cov >= COV_MIN:
                break

        ok = best_cov >= COV_MIN
        if ok and best_df is not None:
            cache_store.save(best_sym, best_df, SIDE_CACHE)
        rows.append(dict(permno=r["permno"], company=r["company"],
                         variants=r["variants"], start=r["start"], end=r["end"],
                         symbol_used=best_sym, coverage=round(best_cov, 3), ok=ok))
        if (i + 1) % 25 == 0 or i + 1 == n:
            got = sum(1 for x in rows if x["ok"])
            print(f"  [{i + 1:>3}/{n}] recovered {got}  (last: {r['company'][:32]:<32} "
                  f"-> {best_sym or '—'} cov={best_cov:.2f})")

    cov_df = pd.DataFrame(rows)
    cov_df.to_csv(os.path.join(OUT, "fetch_coverage.csv"), index=False)
    got = int(cov_df["ok"].sum())
    print("\n" + "=" * 60)
    print(f"fallen-angel fetch: {got}/{n} recovered (coverage >= {COV_MIN:.0%})")
    print(f"  bias (2) recovered   : {got}")
    print(f"  bias (3) residual gap: {n - got}  (delisted/no-data -- deferred)")
    print(f"saved to: sandbox/cache_delisted/   report: sandbox/out/fetch_coverage.csv")


if __name__ == "__main__":
    main()

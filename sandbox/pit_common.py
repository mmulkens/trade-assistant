"""
pit_common.py — Shared point-in-time (PIT) S&P 500 reconstruction, built ONCE and
snapshotted, so every consumer (momentum_pit.py, momentum_blend_tune.py, ...) uses the
same clean universe without reloading ~600 Parquets and rebuilding the membership mask
on every run.

`build_pit(cfg)` returns a `PitData` with:
  P          close-price matrix  (dates x tickers)   — clean universe + survivors
  DV         dollar-volume matrix (same shape)
  mask       PIT membership boolean (dates x have)   — True only during real index tenure
  have       clean-universe columns (PIT names with price)
  surv_cols  today's survivor columns (the biased universe)
  cal        trading calendar restricted to [WIN_START, WIN_END]
  regime_ok  benchmark > 200d SMA (Series on P.index)
  bc         benchmark close (Series on P.index)
  gspc_cagr  ^GSPC CAGR over `cal`
  n_gap      count of delisted spells we could not source (bias ③ residual)

Snapshot: P/DV/mask are cached to out/pit_cache/*.parquet. Pass rebuild=True (or delete
that dir) to force a fresh reconstruction after re-parsing/re-fetching.

The reconstruction logic (always-in core + dated spells, data-ticker resolution via the
fetch-coverage report, ticker-reuse junk drop) is documented in parse_membership.py /
fetch_fallen_angels.py / momentum_pit.py and sandbox/README.md.
"""

import os
from dataclasses import dataclass

import numpy as np
import pandas as pd
import yaml

from data_fetcher import cache as cache_store

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")
SIDE_CACHE = os.path.join(HERE, "cache_delisted")
SNAP = os.path.join(OUT, "pit_cache")

WIN_START = pd.Timestamp("2013-01-01")
WIN_END = pd.Timestamp("2022-12-30")
JUNK_DAILY = 1.0        # drop any series with an in-window |daily move| beyond this (ticker reuse)


@dataclass
class PitData:
    P: pd.DataFrame
    DV: pd.DataFrame
    mask: pd.DataFrame
    have: list
    surv_cols: list
    cal: pd.DatetimeIndex
    regime_ok: pd.Series
    bc: pd.Series
    gspc_cagr: float
    n_gap: int


def load_today_list(path: str) -> list[str]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [x.strip().upper() for x in fh if x.strip() and not x.startswith("#")]


def _load_series(ticker: str, main_dir: str):
    d = cache_store.load(ticker, main_dir)
    if d is None:
        d = cache_store.load(ticker, SIDE_CACHE)
    if d is None or len(d) < 60:
        return None
    if d.index.tz is not None:
        d = d.copy()
        d.index = d.index.tz_localize(None)
    return d


def _cagr(daily_ret: pd.Series, cal: pd.DatetimeIndex) -> float:
    dr = daily_ret.reindex(cal).fillna(0.0)
    return ((1 + dr).prod() ** (1 / (len(cal) / 252)) - 1) * 100


def _resolve_spells(cfg) -> tuple[list, pd.DataFrame, list, int]:
    """always-in core, spells (with a 'data_ticker' we hold prices under), survivors, gap."""
    always_core = load_today_list(os.path.join(OUT, "always_in_core.txt"))
    spells = pd.read_csv(os.path.join(OUT, "spells.csv"), dtype={"permno": str})
    survivors = load_today_list(os.path.join(ROOT, "data_fetcher", "tickers", "sp500.txt"))

    spells["data_ticker"] = spells["resolved_ticker"].fillna("")
    n_gap = 0
    cov_path = os.path.join(OUT, "fetch_coverage.csv")
    if os.path.exists(cov_path):
        cov = pd.read_csv(cov_path, dtype={"permno": str})
        n_gap = int((~cov["ok"]).sum())
        rec = {(r.permno, str(r.start), str(r.end)): (r.symbol_used if r.ok else "")
               for r in cov.itertuples()}
        tf = spells["source"] == "to_fetch"
        spells.loc[tf, "data_ticker"] = [
            rec.get((r.permno, str(r.start), str(r.end)), "") for r in spells[tf].itertuples()
        ]
    spells = spells[spells["data_ticker"] != ""]
    return always_core, spells, survivors, n_gap


def build_pit(cfg: dict | None = None, rebuild: bool = False) -> PitData:
    if cfg is None:
        cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    main_dir = os.path.join(ROOT, cfg["data_fetcher"]["cache_dir"].lstrip("./").rstrip("/"))
    always_core, spells, survivors, n_gap = _resolve_spells(cfg)

    snap_ok = all(os.path.exists(os.path.join(SNAP, f)) for f in ("P.parquet", "DV.parquet", "mask.parquet"))
    if snap_ok and not rebuild:
        P = pd.read_parquet(os.path.join(SNAP, "P.parquet"))
        DV = pd.read_parquet(os.path.join(SNAP, "DV.parquet"))
        mask = pd.read_parquet(os.path.join(SNAP, "mask.parquet"))
    else:
        clean_tickers = sorted(set(always_core) | set(spells["data_ticker"]))
        closes, dvs = {}, {}
        for t in sorted(set(clean_tickers) | set(survivors)):
            d = _load_series(t, main_dir)
            if d is None:
                continue
            closes[t] = d["close"]
            dvs[t] = d["close"] * d["volume"]
        P = pd.DataFrame(closes).sort_index()
        DV = pd.DataFrame(dvs).reindex(P.index)
        P = P[~P.index.duplicated(keep="last")]
        DV = DV[~DV.index.duplicated(keep="last")]

        # drop ticker-reuse contamination (see momentum_pit.py rationale)
        inwin = (P.index >= WIN_START) & (P.index <= WIN_END)
        dret_all = (P / P.shift(1) - 1)[inwin]
        junk = [c for c in P.columns if dret_all[c].abs().max() > JUNK_DAILY]
        if junk:
            P = P.drop(columns=junk)
            DV = DV.drop(columns=junk)

        # PIT membership mask over the clean universe
        have = [t for t in clean_tickers if t in P.columns]
        mask = pd.DataFrame(False, index=P.index, columns=have)
        for t in always_core:
            if t in mask.columns:
                mask.loc[:, t] = True
        for _, s in spells.iterrows():
            t = s["data_ticker"]
            if t in mask.columns:
                a = max(pd.Timestamp(s["start"]), WIN_START)
                b = min(pd.Timestamp(s["end"]), WIN_END)
                mask.loc[(mask.index >= a) & (mask.index <= b), t] = True

        os.makedirs(SNAP, exist_ok=True)
        P.to_parquet(os.path.join(SNAP, "P.parquet"))
        DV.to_parquet(os.path.join(SNAP, "DV.parquet"))
        mask.to_parquet(os.path.join(SNAP, "mask.parquet"))

    have = list(mask.columns)
    surv_cols = [t for t in survivors if t in P.columns]
    b = cache_store.load(cfg["signal_engine"]["benchmark"], main_dir)
    if b.index.tz is not None:
        b = b.copy(); b.index = b.index.tz_localize(None)
    bc = b["close"].reindex(P.index).ffill()
    regime_ok = bc > bc.rolling(200).mean()
    cal = P.index[(P.index >= WIN_START) & (P.index <= WIN_END)]
    gspc_cagr = _cagr(bc.pct_change(), cal)

    return PitData(P=P, DV=DV, mask=mask, have=have, surv_cols=surv_cols, cal=cal,
                   regime_ok=regime_ok, bc=bc, gspc_cagr=gspc_cagr, n_gap=n_gap)

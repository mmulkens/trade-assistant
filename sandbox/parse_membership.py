"""
parse_membership.py — Reconstruct point-in-time S&P 500 membership from the WRDS
"S&P 500 changes over time" export (data/sp500_changes.txt), 2010-2022.

WHY
---
The momentum/benchmark study (walk_forward/sim_results/benchmark_momentum_study_
2026-07.md) used TODAY'S S&P 500 + Nasdaq 100 lists, held across the whole
2013-2022 window. That bakes in two look-ahead biases:

  (1) inclusion look-ahead — a name added to the index in 2019 (because it grew
      huge) sits in today's list, so the backtest holds it from 2013, implicitly
      "knowing" in 2013 that it would become a winner.
  (2) fallen-angel omission — a name that WAS in the index 2013-2017 but has since
      dropped out is absent from today's list, so we never hold it during the years
      it was a legitimate member (usually a laggard on its way out).

Point-in-time (PIT) membership fixes both: on each date the eligible universe is the
set of names ACTUALLY in the index that day. This script builds the raw material
for that reconstruction; momentum_pit.py consumes it.

THE FILE
--------
Tab-separated, one row per membership SPELL:
    Change  PermNo  Company  Ticker  Start  End  YearStart  YearEnd  Year
  - Change   : 'Added'  = spell that BEGAN in-window;  'Removed' = spell that ENDED
               in-window. A per-event label only — either way [Start,End] is the
               full membership interval for that spell.
  - PermNo   : CRSP permanent id — the stable identity (tickers change, this doesn't).
  - Ticker   : comma-separated HISTORICAL ticker variants (renames + share classes),
               e.g. "OKE, ONG". Order is not guaranteed to be newest-first.
  - Start/End: DD/MM/YYYY. End = 30/12/2022 means "still a member at the data cutoff".

CRITICAL GOTCHA — the file is CHANGES-ONLY
------------------------------------------
Names that sat in the index across the ENTIRE window with no add/remove event
(AAPL, MSFT, XOM, JNJ, KO, PG, ...) do NOT appear in the file at all. Verified:
grepping those tickers returns nothing. So membership CANNOT be built from the file
alone. The correct rule is:

    member(d) = { today's-list names that NEVER appear in the file }   # always-in core
              ∪ { file spells where Start <= d <= End }                # dated spells

The always-in core is recovered by set-differencing today's sp500.txt against every
ticker string that appears anywhere in the file.

DATA SOURCING FOR EACH SPELL
----------------------------
Each spell is resolved to ONE "data ticker" — the symbol under which we hold (or
will fetch) its prices:
  - a variant already in today's sp500.txt  -> we have it in ./cache  (bias ①: just mask)
  - else a variant already present in ./cache (Russell 2000 etc.)     (bias ②: free — cached)
  - else -> needs a Yahoo fetch                                       (bias ②/③: to source)
The ./cache already holds 2134 tickers (sp500+nasdaq100+russell2000), so many still-
trading fallen angels are cached for free; only the genuinely-missing need fetching.

OUTPUTS (sandbox/out/)
----------------------
  spells.csv          — cleaned spells overlapping the window, with resolved data ticker
  always_in_core.txt  — today's sp500 names with no file appearance (continuously in)
  to_fetch.csv        — fallen-angel spells whose data ticker is NOT yet cached
  classification.txt  — human-readable summary counts

Run from the repo root:  python sandbox/parse_membership.py
"""

import os
import pandas as pd
import yaml

# --- Window of interest: the clean lab where PIT membership is real ----------
# The changes file ends 30/12/2022, so membership is only trustworthy through then.
# 2013 start mirrors the original momentum study's usable history.
WIN_START = pd.Timestamp("2013-01-01")
WIN_END = pd.Timestamp("2022-12-30")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)


def _cache_has(ticker: str, cache_dir: str) -> bool:
    """True if ./cache holds a Parquet for this ticker (mirrors cache._cache_path)."""
    safe = ticker.replace("^", "_").replace("/", "_").replace(":", "_")
    return os.path.exists(os.path.join(cache_dir, f"{safe}.parquet"))


def load_today_list(path: str) -> list[str]:
    """Read a ticker list file, dropping comments/blanks; upper-cased."""
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            s = line.strip().upper()
            if s and not s.startswith("#"):
                out.append(s)
    return out


def main() -> None:
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    cache_dir = os.path.join(ROOT, cfg["data_fetcher"]["cache_dir"].lstrip("./").rstrip("/"))

    # ---- 1. read + parse the changes file -----------------------------------
    raw = pd.read_csv(os.path.join(ROOT, "data", "sp500_changes.txt"), sep="\t", dtype=str)
    raw.columns = [c.strip() for c in raw.columns]
    # DD/MM/YYYY -> Timestamp (dayfirst); single-digit days like "8/02/2010" are fine.
    raw["Start"] = pd.to_datetime(raw["Start"].str.strip(), dayfirst=True, errors="coerce")
    raw["End"] = pd.to_datetime(raw["End"].str.strip(), dayfirst=True, errors="coerce")
    # Ticker variants: split the comma-separated list, strip, upper-case, drop blanks.
    raw["variants"] = raw["Ticker"].fillna("").apply(
        lambda s: [t.strip().upper() for t in s.split(",") if t.strip()]
    )

    n_all = len(raw)
    # ---- 2. keep only spells overlapping the 2013-2022 window ---------------
    overlap = (raw["End"] >= WIN_START) & (raw["Start"] <= WIN_END)
    spells = raw[overlap].copy().reset_index(drop=True)

    # ---- 3. today's S&P 500 list + every ticker string in the file ----------
    today = set(load_today_list(os.path.join(ROOT, "data_fetcher", "tickers", "sp500.txt")))
    file_tickers = set()
    for vs in raw["variants"]:
        file_tickers.update(vs)

    # ---- 4. always-in core: today's names that never appear in the file -----
    # (a today's-member with no spell never had an add/remove event => continuously in)
    always_core = sorted(today - file_tickers)

    # ---- 5. resolve each in-window spell to a single data ticker ------------
    rows = []
    for _, r in spells.iterrows():
        variants = r["variants"]
        in_today = [v for v in variants if v in today]
        in_cache = [v for v in variants if _cache_has(v, cache_dir)]
        if in_today:
            resolved, source = in_today[0], "today_list"      # bias (1): already held
        elif in_cache:
            resolved, source = in_cache[0], "cached"           # bias (2): free from ./cache
        else:
            # bias ②/③: must be fetched. Best-guess symbol = last variant (usually the
            # most recent), but the fetch script will try every variant in turn.
            resolved, source = (variants[-1] if variants else ""), "to_fetch"
        rows.append(dict(
            permno=r["PermNo"], company=r["Company"], change=r["Change"],
            variants="|".join(variants), resolved_ticker=resolved, source=source,
            start=r["Start"].date(), end=r["End"].date(),
            still_in=(r["End"] >= WIN_END),
        ))
    out = pd.DataFrame(rows)
    out.to_csv(os.path.join(OUT, "spells.csv"), index=False)

    with open(os.path.join(OUT, "always_in_core.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(always_core) + "\n")

    to_fetch = out[out["source"] == "to_fetch"].copy()
    to_fetch.to_csv(os.path.join(OUT, "to_fetch.csv"), index=False)

    # ---- 6. summary ---------------------------------------------------------
    n_today_spell = (out["source"] == "today_list").sum()
    n_cached = (out["source"] == "cached").sum()
    n_fetch = (out["source"] == "to_fetch").sum()
    lines = [
        f"changes file rows (spells)            : {n_all}",
        f"  ... overlapping {WIN_START.date()}..{WIN_END.date()}   : {len(spells)}",
        "",
        f"today's sp500.txt tickers             : {len(today)}",
        f"always-in core (never in file)        : {len(always_core)}",
        "",
        "in-window spells resolved by source:",
        f"  today_list (bias 1, already cached) : {n_today_spell}",
        f"  cached     (bias 2, free in ./cache): {n_cached}",
        f"  to_fetch   (bias 2/3, need Yahoo)   : {n_fetch}",
        "",
        f"distinct data tickers (clean universe): "
        f"{len(set(always_core) | set(out['resolved_ticker']) - {''})}",
        f"distinct PermNos in-window            : {out['permno'].nunique()}",
    ]
    summary = "\n".join(lines)
    with open(os.path.join(OUT, "classification.txt"), "w", encoding="utf-8") as fh:
        fh.write(summary + "\n")
    print(summary)
    print(f"\nwrote: {os.path.join('sandbox', 'out')}/  (spells.csv, always_in_core.txt, to_fetch.csv, classification.txt)")


if __name__ == "__main__":
    main()

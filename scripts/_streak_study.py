# ---------------------------------------------------------------------------
# _streak_study.py — exploratory: what happens after 10 consecutive up/down bars
#
# Throwaway research script (leading underscore = not part of the package).
#
# Method:
#   - Sample N tickers from the Parquet cache (seeded, reproducible).
#   - Direction of each bar = sign(close - prev_close):  +1 up, -1 down.
#   - An "event" fires on the first bar a streak REACHES `STREAK_LEN`, so a
#     12-day run counts as one event (no overlap double-counting).
#   - From the event bar's close, measure forward simple returns at several
#     horizons and compare against the all-bars baseline for the same sample.
# ---------------------------------------------------------------------------

from pathlib import Path
import random

import numpy as np
import pandas as pd

CACHE_DIR = Path(r"C:\Users\matth\trade-assistant\cache")
N_TICKERS = 100
STREAK_LEN = 10
HORIZONS = [1, 3, 5, 10, 20]
SEED = 42


def consecutive_run_length(direction: np.ndarray) -> np.ndarray:
    """Return array where element i = length of the current same-direction run
    ending at bar i (counting only +1 for up-run / -1 for down-run separately)."""
    up_run = np.zeros(len(direction), dtype=int)
    dn_run = np.zeros(len(direction), dtype=int)
    u = d = 0
    for i, s in enumerate(direction):
        if s > 0:
            u += 1; d = 0
        elif s < 0:
            d += 1; u = 0
        else:
            u = 0; d = 0
        up_run[i] = u
        dn_run[i] = d
    return up_run, dn_run


def forward_returns(close: np.ndarray, idx: int, horizons) -> dict:
    """Simple forward return close[idx+h]/close[idx]-1 for each horizon (NaN if past end)."""
    out = {}
    base = close[idx]
    for h in horizons:
        j = idx + h
        out[h] = (close[j] / base - 1.0) if j < len(close) else np.nan
    return out


def summarize(rows: list[dict], horizons) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    recs = []
    for h in horizons:
        col = df[f"h{h}"].dropna()
        # Winsorize at 1st/99th pct so split-adjust artifacts (e.g. a 0.001
        # close producing a 34,000% return) don't dominate the mean.
        lo, hi = col.quantile(0.01), col.quantile(0.99)
        wins = col.clip(lo, hi)
        recs.append({
            "horizon": h,
            "n": len(col),
            "mean_%": 100 * wins.mean(),      # winsorized mean
            "median_%": 100 * col.median(),
            "win_%": 100 * (col > 0).mean(),
            "std_%": 100 * wins.std(),
        })
    return pd.DataFrame(recs).set_index("horizon")


def main() -> None:
    all_files = sorted(CACHE_DIR.glob("*.parquet"))
    random.seed(SEED)
    sample = random.sample(all_files, min(N_TICKERS, len(all_files)))
    print(f"Cache has {len(all_files)} tickers; sampling {len(sample)} (seed={SEED}).\n")

    up_events, dn_events, baseline = [], [], []
    n_used = 0
    total_bars = 0

    for path in sample:
        try:
            df = pd.read_parquet(path)
        except Exception:
            continue
        if len(df) < 60 or "close" not in df.columns:
            continue
        close = df["close"].to_numpy(dtype=float)
        if np.isnan(close).any():
            close = pd.Series(close).ffill().bfill().to_numpy()
        n_used += 1
        total_bars += len(close)

        direction = np.sign(np.diff(close, prepend=close[0]))
        up_run, dn_run = consecutive_run_length(direction)

        ticker = path.stem
        for i in range(len(close)):
            if close[i] < 1.0:        # skip penny/artifact bars (bad base price)
                continue
            # baseline: every bar's forward returns
            fr = forward_returns(close, i, HORIZONS)
            baseline.append({f"h{h}": fr[h] for h in HORIZONS})
            # event triggers only on the bar a streak first reaches STREAK_LEN
            if up_run[i] == STREAK_LEN:
                up_events.append({"ticker": ticker, **{f"h{h}": fr[h] for h in HORIZONS}})
            if dn_run[i] == STREAK_LEN:
                dn_events.append({"ticker": ticker, **{f"h{h}": fr[h] for h in HORIZONS}})

    print(f"Tickers used: {n_used} | total bars scanned: {total_bars:,}")
    print(f"{STREAK_LEN}-up-bar events:   {len(up_events):,}")
    print(f"{STREAK_LEN}-down-bar events: {len(dn_events):,}\n")

    pd.set_option("display.float_format", lambda v: f"{v:7.2f}")

    print("=" * 64)
    print(f"BASELINE - forward returns from EVERY bar (n={len(baseline):,})")
    print("=" * 64)
    print(summarize(baseline, HORIZONS).to_string())

    print("\n" + "=" * 64)
    print(f"AFTER {STREAK_LEN} CONSECUTIVE UP BARS (green)")
    print("=" * 64)
    print(summarize(up_events, HORIZONS).to_string())

    print("\n" + "=" * 64)
    print(f"AFTER {STREAK_LEN} CONSECUTIVE DOWN BARS")
    print("=" * 64)
    print(summarize(dn_events, HORIZONS).to_string())

    # Edge vs baseline (mean forward return difference, in basis points)
    bl = summarize(baseline, HORIZONS)
    up = summarize(up_events, HORIZONS)
    dn = summarize(dn_events, HORIZONS)
    print("\n" + "=" * 64)
    print("EDGE vs BASELINE  (mean forward return delta, basis points)")
    print("=" * 64)
    edge = pd.DataFrame({
        "up_edge_bps": (up["mean_%"] - bl["mean_%"]) * 100,
        "down_edge_bps": (dn["mean_%"] - bl["mean_%"]) * 100,
        "up_win_%": up["win_%"],
        "down_win_%": dn["win_%"],
        "baseline_win_%": bl["win_%"],
    })
    print(edge.to_string())


if __name__ == "__main__":
    main()

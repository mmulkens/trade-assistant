"""
marubozu_macd.py — Event study of a "MACD trough + bullish Marubozu" reversal pattern on a
handful of highly liquid names and on the S&P 500 index itself.

The pattern (all three evaluated on the signal bar t, fully known at that bar's close):

  1. macd_line[t] < 0                                    we are buying inside a down-leg
  2. hist[t] < 0  and  hist[t] > hist[t-1]               still red, but LIGHTER than yesterday
  3. close[t] > open[t]  and  (close-open) >= BODY*(high-low)      bullish Marubozu

Entry is the NEXT bar's open (the signal only completes at the close of t, so t's close is
not tradeable in a rules-only system), exit is the close h bars after the signal bar.

Measuring a raw hit rate on such a pattern is meaningless on its own — stocks drift up, so
*any* long entry wins ~53% of the time. Every number here is therefore reported against two
null models:

  * unconditional  — the same entry/exit rule fired on EVERY bar of the same names over the
                     same window. This is the "what did doing nothing special get you" bar.
  * common-shift permutation — the whole event mask is circularly shifted in time by a random
                     offset, identically for every ticker, 2000 times. This keeps the number
                     of events per name AND their cross-sectional clustering (market-wide down
                     days fire many names at once) intact, and only breaks the link between
                     the signal and the dates it lands on. A naive per-name random sample would
                     understate the variance badly precisely because of that clustering.

Also reported: an ablation of the three gates (which one actually carries the effect), a sweep
of the Marubozu body threshold, a 200d-SMA regime split, a per-name breakdown, and MFE/MAE
over the hold window (what a stop under the signal bar's low would have cost).

Run from the repo root:
    python sandbox/marubozu_macd.py
    python sandbox/marubozu_macd.py --tickers AAPL,MSFT,NVDA --body 0.8 --horizons 1,3,5,10
"""

import argparse
import os
import sys

import numpy as np
import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from data_fetcher import cache as cache_store  # noqa: E402
from signal_engine.indicators import macd  # noqa: E402

OUT = os.path.join(HERE, "out")
BENCH = "^GSPC"


# ---------------------------------------------------------------------------
# Universe
# ---------------------------------------------------------------------------
def pick_liquid(cache_dir: str, cal: pd.DatetimeIndex, top: int) -> list[str]:
    """Return the `top` most liquid names in the cache over `cal`.

    Liquidity = median daily dollar volume across the study window. Names are required to
    cover >=95% of the benchmark calendar so the ranking is not won by a short recent listing
    with a huge headline volume.

    Note the survivorship caveat: this ranks on the FULL window, so it is "the names that are
    liquid today, tested back to 2013". For mega-caps that is close to how you would actually
    trade a short watchlist, but it is not a point-in-time selection.
    """
    # The scan reads every Parquet in the cache, so the ranking is snapshotted — the window is
    # part of the key so a different --start/--end rebuilds it.
    snap = os.path.join(OUT, f"liquidity_{cal[0].date()}_{cal[-1].date()}.csv")
    if os.path.exists(snap):
        return pd.read_csv(snap)["ticker"].head(top).tolist()

    files = [f for f in os.listdir(cache_dir) if f.endswith(".parquet")]
    need = int(0.95 * len(cal))
    rows = []
    for f in files:
        tic = f[:-8]
        if tic.startswith("_"):  # index files (_GSPC) — handled separately
            continue
        try:
            df = pd.read_parquet(os.path.join(cache_dir, f), columns=["close", "volume"])
        except Exception:
            continue
        df = df.loc[(df.index >= cal[0]) & (df.index <= cal[-1])]
        if len(df) < need:
            continue
        rows.append((tic, float((df["close"] * df["volume"]).median())))
    rows.sort(key=lambda r: -r[1])
    os.makedirs(OUT, exist_ok=True)
    pd.DataFrame(rows, columns=["ticker", "median_dollar_volume"]).to_csv(snap, index=False)
    return [t for t, _ in rows[:top]]


# ---------------------------------------------------------------------------
# Per-ticker feature build
# ---------------------------------------------------------------------------
def build(df: pd.DataFrame, fast: int, slow: int, sig: int, body: float) -> pd.DataFrame:
    """Attach MACD, the three pattern gates and the 200d regime flag to one OHLCV frame."""
    out = df.copy()
    line, _, hist = macd(out["close"], fast, slow, sig)
    out["macd_line"] = line
    out["hist"] = hist

    rng = (out["high"] - out["low"]).replace(0.0, np.nan)  # guard flat bars (div-by-zero)
    out["body_frac"] = (out["close"] - out["open"]) / rng

    out["g_macd"] = out["macd_line"] < 0                       # gate 1: below-zero MACD line
    out["g_hist"] = (out["hist"] < 0) & (out["hist"] > out["hist"].shift(1))   # gate 2: red→lighter red
    out["g_maru"] = (out["close"] > out["open"]) & (out["body_frac"] >= body)  # gate 3: bullish Marubozu
    # "First up-tick" variant: yesterday the histogram was still falling, so today is the
    # actual turn rather than the third bar of an already-rising histogram.
    out["g_first"] = out["g_hist"] & (out["hist"].shift(1) <= out["hist"].shift(2))

    out["sma200"] = out["close"].rolling(200).mean()
    out["above200"] = out["close"] > out["sma200"]
    return out


def matrices(frames: dict[str, pd.DataFrame], cal: pd.DatetimeIndex, horizons: list[int]):
    """Reshape the per-ticker frames into aligned (dates x tickers) numpy matrices.

    Everything downstream (event selection, permutation, ablation) is then pure matrix work,
    which is what makes the common-shift null cheap: one np.roll per permutation.

    Returns (gates, fwd, extras) where
      gates  — dict of bool matrices, one per gate name
      fwd    — dict h -> float matrix of the return from the NEXT open to the close h bars
               after the signal bar (NaN where the trade would run off the end of the data)
      extras — MFE/MAE over the hold window, stop distance, the signal bar's body fraction,
               a close-entry return set (to price the overnight gap), and a validity mask
    """
    tics = list(frames)
    T, N = len(cal), len(tics)
    gate_names = ["g_macd", "g_hist", "g_maru", "g_first", "above200"]
    gates = {g: np.zeros((T, N), dtype=bool) for g in gate_names}
    fwd = {h: np.full((T, N), np.nan) for h in horizons}
    fwd_c = {h: np.full((T, N), np.nan) for h in horizons}   # same exits, entry at signal close
    body = np.full((T, N), np.nan)
    hmax = max(horizons)
    mfe = np.full((T, N), np.nan)
    mae = np.full((T, N), np.nan)
    stopdist = np.full((T, N), np.nan)
    valid = np.zeros((T, N), dtype=bool)

    for j, t in enumerate(tics):
        d = frames[t].reindex(cal)
        o, h_, l_, c = (d["open"].to_numpy(), d["high"].to_numpy(),
                        d["low"].to_numpy(), d["close"].to_numpy())
        for g in gate_names:
            gates[g][:, j] = d[g].fillna(False).to_numpy(dtype=bool)

        # Entry = next bar's open. Shift the open back by one so entry[i] is what a signal on
        # bar i actually pays.
        entry = np.roll(o, -1)
        entry[-1] = np.nan
        for h in horizons:
            exit_c = np.roll(c, -h)
            exit_c[-h:] = np.nan
            fwd[h][:, j] = exit_c / entry - 1.0
            fwd_c[h][:, j] = exit_c / c - 1.0   # entry at the signal bar's own close
        body[:, j] = d["body_frac"].to_numpy()

        # MFE/MAE across the longest hold window, measured from the entry price.
        hi = pd.Series(h_).rolling(hmax).max().shift(-hmax).to_numpy()   # highs over [i+1, i+hmax]
        lo = pd.Series(l_).rolling(hmax).min().shift(-hmax).to_numpy()
        mfe[:, j] = hi / entry - 1.0
        mae[:, j] = lo / entry - 1.0
        stopdist[:, j] = l_ / entry - 1.0     # signal bar's low vs entry = "stop under the bar"

        valid[:, j] = np.isfinite(entry) & np.isfinite(d["macd_line"].to_numpy())

    return tics, gates, fwd, {"mfe": mfe, "mae": mae, "stop": stopdist, "valid": valid,
                              "body": body, "fwd_close": fwd_c}


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------
def describe(vals: np.ndarray) -> dict:
    v = vals[np.isfinite(vals)]
    if v.size == 0:
        return {"n": 0, "mean": np.nan, "med": np.nan, "win": np.nan}
    return {"n": int(v.size), "mean": float(v.mean() * 100),
            "med": float(np.median(v) * 100), "win": float((v > 0).mean() * 100)}


def perm_pvalue(mask: np.ndarray, fwd: np.ndarray, guard: int = 20) -> tuple[float, float]:
    """One-sided p-value from the common-shift null (see module docstring).

    The null shifts the event mask in time by the same offset for every ticker, so a permuted
    draw keeps the real number of events per name AND their market-wide clustering, and only
    breaks the link to the dates they landed on.

    Rather than sampling offsets, this evaluates ALL T of them exactly. The mean forward return
    at offset o is a circular cross-correlation of the mask with the return matrix

        num[o] = SUM_ij mask[i,j] * fwd[(i+o) mod T, j]

    which the convolution theorem turns into one FFT pair per matrix instead of T passes.
    Offsets within `guard` bars of zero are dropped — they still overlap the real events.
    Returns (p-value, mean of the null distribution in %).
    """
    T = mask.shape[0]
    M = mask.astype(float)
    F = np.nan_to_num(fwd)                    # NaN entries contribute 0 to the sum ...
    fin = np.isfinite(fwd).astype(float)      # ... and are excluded from the count
    fm = np.conj(np.fft.rfft(M, axis=0))
    num = np.fft.irfft(fm * np.fft.rfft(F, axis=0), n=T, axis=0).sum(axis=1)
    den = np.fft.irfft(fm * np.fft.rfft(fin, axis=0), n=T, axis=0).sum(axis=1)
    means = num / np.where(den > 0.5, den, np.nan)

    obs = means[0]
    keep = np.ones(T, dtype=bool)
    keep[:guard] = False
    keep[T - guard:] = False
    null = means[keep]
    null = null[np.isfinite(null)]
    return float((null >= obs).mean()), float(null.mean() * 100)


def line(label: str, d: dict, extra: str = "") -> str:
    if d["n"] == 0:
        return f"  {label:<28} {'—':>6}"
    return (f"  {label:<28} {d['n']:>6}  {d['mean']:>8.2f}%  {d['med']:>8.2f}%  "
            f"{d['win']:>6.1f}%  {extra}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", default="", help="comma list; default = top-N by liquidity")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--body", type=float, default=0.9, help="Marubozu body/range threshold")
    ap.add_argument("--start", default="2013-01-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--horizons", default="1,3,5,10,20")
    ap.add_argument("--first-turn", action="store_true", help="also require today = first up-tick")
    args = ap.parse_args()

    cfg = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
    cache_dir = os.path.join(ROOT, cfg["data_fetcher"]["cache_dir"].lstrip("./"))
    fast = cfg["signal_engine"]["macd_fast"]
    slow = cfg["signal_engine"]["macd_slow"]
    sigp = cfg["signal_engine"]["macd_signal_period"]
    horizons = [int(x) for x in args.horizons.split(",")]

    bench = cache_store.load(BENCH, cache_dir)
    cal = bench.loc[(bench.index >= args.start) & (bench.index <= args.end)].index

    tickers = ([t.strip().upper() for t in args.tickers.split(",") if t.strip()]
               if args.tickers else pick_liquid(cache_dir, cal, args.top))

    frames = {}
    for t in tickers:
        df = cache_store.load(t, cache_dir)
        if df is None:
            print(f"  ! no cache for {t}")
            continue
        frames[t] = build(df.loc[(df.index >= args.start) & (df.index <= args.end)],
                          fast, slow, sigp, args.body)

    print("=" * 96)
    print("MACD-trough + bullish-Marubozu reversal — event study")
    print("=" * 96)
    print(f"window     {cal[0].date()} .. {cal[-1].date()}  ({len(cal)} bars)")
    print(f"MACD       {fast}/{slow}/{sigp} on close     Marubozu body >= {args.body:.2f} x range")
    print(f"entry      next bar's open      exit: close of signal bar + h")
    print(f"universe   {len(frames)} names: {', '.join(frames)}")
    if args.first_turn:
        print("variant    first-up-tick required (hist was still falling yesterday)")

    tics, gates, fwd, ex = matrices(frames, cal, horizons)
    valid = ex["valid"]

    core = gates["g_macd"] & gates["g_hist"] & gates["g_maru"] & valid
    if args.first_turn:
        core &= gates["g_first"]

    ndates = int((core.any(axis=1)).sum())
    print(f"\nsignals    {int(core.sum())} events on {ndates} distinct dates "
          f"({core.sum() / max(valid.sum(), 1) * 100:.2f}% of all bars, "
          f"{core.sum() / max(ndates, 1):.1f} names per firing date)")

    # --- headline: pattern vs unconditional vs permutation ------------------
    print("\n" + "-" * 96)
    print("FORWARD RETURN FROM ENTRY  (mean / median / win-rate)")
    print("-" * 96)
    print(f"  {'':<28} {'n':>6}  {'mean':>8}  {'median':>8}  {'win':>6}   edge vs base   perm p")
    for h in horizons:
        f = fwd[h]
        ev = describe(np.where(core, f, np.nan))
        base = describe(np.where(valid, f, np.nan))
        p, nullmean = perm_pvalue(core, f)
        edge = ev["mean"] - base["mean"]
        print(line(f"h={h:<3} pattern", ev, f"{edge:>+7.2f}pp      {p:.3f}"))
        print(line(f"     all-bars baseline", base))

    # --- ablation ------------------------------------------------------------
    print("\n" + "-" * 96)
    print("GATE ABLATION  (which of the three actually carries it)")
    print("-" * 96)
    combos = {
        "1. MACD line < 0": gates["g_macd"],
        "2. hist red & rising": gates["g_hist"],
        "3. bullish Marubozu": gates["g_maru"],
        "1+2": gates["g_macd"] & gates["g_hist"],
        "1+3": gates["g_macd"] & gates["g_maru"],
        "2+3": gates["g_hist"] & gates["g_maru"],
        "1+2+3 (pattern)": gates["g_macd"] & gates["g_hist"] & gates["g_maru"],
        "1+2+3 +first-turn": gates["g_macd"] & gates["g_hist"] & gates["g_maru"] & gates["g_first"],
    }
    hs = [h for h in horizons if h in (5, 10)] or horizons[:2]
    print(f"  {'':<28} {'n':>6}  " + "  ".join(f"{'h=' + str(h) + ' mean':>12}" for h in hs))
    for name, m in combos.items():
        m = m & valid
        cells = "  ".join(f"{describe(np.where(m, fwd[h], np.nan))['mean']:>11.2f}%" for h in hs)
        print(f"  {name:<28} {int(m.sum()):>6}  {cells}")
    base_cells = "  ".join(f"{describe(np.where(valid, fwd[h], np.nan))['mean']:>11.2f}%" for h in hs)
    print(f"  {'all bars (baseline)':<28} {int(valid.sum()):>6}  {base_cells}")

    # --- body-threshold sweep ------------------------------------------------
    print("\n" + "-" * 96)
    print("MARUBOZU BODY THRESHOLD SWEEP  (gates 1+2 fixed)")
    print("-" * 96)
    h0 = horizons[len(horizons) // 2]
    print(f"  {'body >=':<28} {'n':>6}  {'mean':>8}  {'median':>8}  {'win':>6}   (h={h0})")
    for b in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95):
        bmask = np.zeros_like(valid)
        for j, t in enumerate(tics):
            bf = frames[t].reindex(cal)
            bmask[:, j] = ((bf["close"] > bf["open"]) & (bf["body_frac"] >= b)).fillna(False).to_numpy()
        m = gates["g_macd"] & gates["g_hist"] & bmask & valid
        print(line(f"{b:.2f}", describe(np.where(m, fwd[h0], np.nan))))

    # --- candle strength -----------------------------------------------------
    # The ablation above says gate 3 SUBTRACTS. This isolates why: with gates 1+2 held fixed,
    # sort every qualifying bar by how strong its candle was and read the forward return off
    # the ladder. A monotone decline top-to-bottom means the strong close is being paid for.
    print("\n" + "-" * 96)
    print("CANDLE-STRENGTH LADDER  (gates 1+2 fixed; body = (close-open)/(high-low))")
    print("-" * 96)
    base12 = gates["g_macd"] & gates["g_hist"] & valid
    bf = ex["body"]
    buckets = [("body <= -0.5  (bearish Marubozu)", bf <= -0.5),
               ("-0.5 .. -0.1  (down bar)", (bf > -0.5) & (bf <= -0.1)),
               ("-0.1 ..  0.1  (doji)", (bf > -0.1) & (bf <= 0.1)),
               (" 0.1 ..  0.5  (mild up)", (bf > 0.1) & (bf <= 0.5)),
               (" 0.5 ..  0.9  (strong up)", (bf > 0.5) & (bf < 0.9)),
               (" 0.9+         (bull Marubozu)", bf >= 0.9)]
    print(f"  {'':<34} {'n':>6}  " + "  ".join(f"{'h=' + str(h):>10}" for h in hs) + "     perm p (h=%d)" % hs[-1])
    for nm, bmask in buckets:
        m = base12 & bmask   # NaN body (flat bar) compares False, so it drops out here
        cells = "  ".join(f"{describe(np.where(m, fwd[h], np.nan))['mean']:>9.2f}%" for h in hs)
        pv, _ = perm_pvalue(m, fwd[hs[-1]])
        print(f"  {nm:<34} {int(m.sum()):>6}  {cells}      {pv:.3f}")
    cells = "  ".join(f"{describe(np.where(valid, fwd[h], np.nan))['mean']:>9.2f}%" for h in hs)
    print(f"  {'all bars (baseline)':<34} {int(valid.sum()):>6}  {cells}")

    # Same ladder on two disjoint halves of the window. A monotone relationship that only
    # exists in one half is a period artefact, not an effect.
    mid = len(cal) // 2
    hdr = "  ".join(f"{'h=' + str(h) + ' 1st':>9} {'2nd':>8}" for h in hs)
    print(f"\n  time split at {cal[mid].date()}")
    print(f"  {'':<34} {hdr}")

    def halves(m: np.ndarray) -> str:
        m1, m2 = m.copy(), m.copy()
        m1[mid:, :] = False
        m2[:mid, :] = False
        out = []
        for h in hs:
            d1 = describe(np.where(m1, fwd[h], np.nan))
            d2 = describe(np.where(m2, fwd[h], np.nan))
            out.append(f"{d1['mean']:>8.2f}% {d2['mean']:>7.2f}%")
        return "  ".join(out)

    for nm, bmask in buckets:
        print(f"  {nm:<34} {halves(base12 & bmask)}")
    print(f"  {'all bars (baseline)':<34} {halves(valid)}")

    # --- entry timing --------------------------------------------------------
    # If the pattern's move is real but is handed over in the overnight gap, entering at the
    # signal bar's close would capture it and entering at the next open would not.
    print("\n" + "-" * 96)
    print("ENTRY TIMING  (pattern events; same exits)")
    print("-" * 96)
    print(f"  {'':<28} {'n':>6}  " + "  ".join(f"{'h=' + str(h):>10}" for h in horizons))
    for nm, src in (("entry = next open", fwd), ("entry = signal close", ex["fwd_close"])):
        cells = "  ".join(f"{describe(np.where(core, src[h], np.nan))['mean']:>9.2f}%" for h in horizons)
        print(f"  {nm:<28} {int(core.sum()):>6}  {cells}")
    # close-entry minus open-entry over the same exit is (to first order) the overnight gap.
    gap = describe(np.where(core, ex["fwd_close"][horizons[0]] - fwd[horizons[0]], np.nan))
    print(f"  {'overnight gap (close->open)':<28} {gap['n']:>6}  mean {gap['mean']:>+7.2f}%")

    # --- regime split --------------------------------------------------------
    print("\n" + "-" * 96)
    print(f"REGIME SPLIT  (stock's own 200d SMA, h={h0})")
    print("-" * 96)
    print(f"  {'':<28} {'n':>6}  {'mean':>8}  {'median':>8}  {'win':>6}")
    print(line("above 200d SMA", describe(np.where(core & gates["above200"], fwd[h0], np.nan))))
    print(line("below 200d SMA", describe(np.where(core & ~gates["above200"], fwd[h0], np.nan))))

    # --- per-name ------------------------------------------------------------
    print("\n" + "-" * 96)
    print(f"PER-NAME  (h={h0})")
    print("-" * 96)
    rows = []
    for j, t in enumerate(tics):
        m = np.zeros_like(core)
        m[:, j] = core[:, j]
        v = np.zeros_like(valid)
        v[:, j] = valid[:, j]
        e = describe(np.where(m, fwd[h0], np.nan))
        b = describe(np.where(v, fwd[h0], np.nan))
        rows.append((t, e, b))

    if len(rows) <= 25:
        print(f"  {'':<28} {'n':>6}  {'mean':>8}  {'median':>8}  {'win':>6}   baseline")
        for t, e, b in rows:
            print(line(t, e, f"{b['mean']:>7.2f}%"))
    else:
        # Too many names to list: what matters is only whether the pattern beats each name's
        # OWN baseline more often than a coin would.
        beat = [r for r in rows if np.isfinite(r[1]["mean"]) and r[1]["mean"] > r[2]["mean"]]
        exc = np.array([r[1]["mean"] - r[2]["mean"] for r in rows if np.isfinite(r[1]["mean"])])
        print(f"  {len(beat)}/{len(rows)} names beat their own baseline ({len(beat) / len(rows) * 100:.0f}%) "
              f"— median excess {np.median(exc):+.2f}pp, mean {exc.mean():+.2f}pp")
        rows.sort(key=lambda r: -(r[1]["mean"] - r[2]["mean"]) if np.isfinite(r[1]["mean"]) else 0)
        print(f"  {'':<28} {'n':>6}  {'mean':>8}  {'median':>8}  {'win':>6}   baseline")
        for t, e, b in rows[:5] + rows[-5:]:
            print(line(t, e, f"{b['mean']:>7.2f}%"))

    # --- excursions ----------------------------------------------------------
    print("\n" + "-" * 96)
    print(f"EXCURSIONS over the {max(horizons)}-bar hold  (from entry)")
    print("-" * 96)
    for nm, arr in (("MFE (best high)", ex["mfe"]), ("MAE (worst low)", ex["mae"]),
                    ("signal bar low vs entry", ex["stop"])):
        d = describe(np.where(core, arr, np.nan))
        print(f"  {nm:<28} {d['n']:>6}  mean {d['mean']:>7.2f}%   median {d['med']:>7.2f}%")
    stop_hit = np.where(core, ex["mae"] <= ex["stop"], False)
    print(f"  {'stop-under-bar hit rate':<28} {stop_hit.sum() / max(core.sum(), 1) * 100:>6.1f}%")

    # --- dump ---------------------------------------------------------------
    os.makedirs(OUT, exist_ok=True)
    ii, jj = np.where(core)
    rec = pd.DataFrame({
        "date": cal[ii], "ticker": [tics[j] for j in jj],
        "above200": gates["above200"][ii, jj],
        "stop_pct": ex["stop"][ii, jj] * 100,
        "mfe_pct": ex["mfe"][ii, jj] * 100, "mae_pct": ex["mae"][ii, jj] * 100,
        **{f"fwd{h}_pct": fwd[h][ii, jj] * 100 for h in horizons},
    }).sort_values("date")
    path = os.path.join(OUT, "marubozu_events.csv")
    rec.to_csv(path, index=False)
    print(f"\n  {len(rec)} events written to {os.path.relpath(path, ROOT)}")


if __name__ == "__main__":
    main()

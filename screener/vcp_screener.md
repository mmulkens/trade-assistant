# VCP Screener

The VCP Screener is a standalone, once-daily scanner that surfaces equities exhibiting a **Volatility Contraction Pattern** (VCP) and emits a **ranked watchlist for manual review**. It is deliberately *not* a trading strategy: it produces a watchlist, never orders, and it is **not** registered as a Walk-Forward strategy (A/B/C/D). It never enters the WF hot loop — its breakpoint base-detector is `O(candidate-knots)` per name and belongs in a once-daily pass only.

```
Data Fetcher ──► (Parquet cache) ──► VCP Screener ──► ranked watchlist (CSV + SQLite + console)
                                      (this module)     reviewed by hand; no execution path
```

This module is also the **proving ground for the breakpoint base-detector**. It runs once daily (cost is tolerable), has no execution stakes, and logs the value behind every gate — even for rejected names — so thresholds can be calibrated against *observed distributions* rather than intuition. Metrics that empirically earn their place here may later be promoted into an executable WF gate; that promotion is out of scope for v1.

---

## What it produces

For every surviving name, as of `prev_date`, a `WatchlistRow` with identity, the relative-strength rank, the located base geometry, the base-dependent refinement outputs, liquidity diagnostics, and a rank score. The headline schema (design brief §9), plus the extra diagnostics the proving-ground role needs:

| Field | Meaning |
|---|---|
| `ticker`, `home_market`, `actionable` | Identity; `actionable=False` for non-US (watchlist-only until an EU execution path exists). |
| `scan_date`, `run_timestamp` | The as-of bar (`prev_date`) and the UTC run time. |
| `rs_rank`, `rs_metric` | Cross-sectional RS percentile within the home market (1–99) and the blended relative return behind it. |
| `atr20_atr100` | ATR contraction ratio (Step 3), recorded even when the Step-3 gate is disabled. |
| `base_start`, `base_length` | The located consolidation: calendar start date and length in bars. |
| `left_slope`, `left_r2` | The advancing leg: log-price %/day and fit quality. |
| `right_slope`, `right_r2` | The base leg: near-zero slope and (for inspection) fit. |
| `breakpoint_jitter` | Max bars the detected `base_start` moved over the stability lookback. |
| `telescope_ok`, `telescope_r1/r2/r3` | Progressive-contraction ordering check and its three adjacent-scale ratios. |
| `tightness_ok`, `max_daily_range_pct` | Strict-persistence tightness and the worst single-bar range in the final window. |
| `per_contraction_dryup` | Base-scoped volume dry-up (late half ÷ early half of the base). |
| `dist_from_pivot_pct`, `final_contraction_depth_atr` | Pivot geometry; depth in pre-contraction ATR100 units. |
| `base_length_ok` | Base length within `[min_base, max_base]`. |
| `price`, `dollar_vol_median_ref` | Liquidity diagnostics (dollar volume in the reference currency). |
| `rank_score`, `rank` | The sort key (v1 = `rs_rank`) and the 1-based watchlist position. |

Output lands three ways: a timestamped **CSV** (`reports/vcp_watchlist_<scan_date>.csv`, all fields — doubles as a calibration export), an append-only **SQLite** table (`data/screener.db`, queryable history for a future dashboard), and a compact **console** table.

---

## How to run

```bash
# Screen the full watchlist (watchlist.*_file entries in config.yaml)
python -m screener

# Screen specific tickers
python -m screener AAPL MSFT NVDA

# Screen as of a past completed trading day (backtest-style)
python -m screener --as-of 2026-06-30

# CSV + console only, no SQLite
python -m screener --no-db

# Print only the top N (CSV/DB still get everything)
python -m screener --limit 25
```

Logs are JSON-lines at `logs/screener_YYYY-MM-DD.jsonl`: an INFO funnel summary per run, and (at DEBUG) every rejected name with its gate values.

---

## Architecture

The screener mirrors the signal engine's **two-phase shape** so the discipline and the predicates are familiar and portable:

- **`prepare(tickers)`** — loads full OHLCV **once** from the real Parquet cache (never via the Walker, exactly as the signal engine's `prepare()` does) and pre-computes every series each gate reads (SMAs, ATR20/ATR100, median dollar volume, the RS line vs the home benchmark). Names with fewer than `min_bars` of history are dropped here.
- **`scan(prepared, as_of_date)`** — slices to the as-of bar and applies the pipeline with no recomputation.

Indicator math is **imported from the shared modules**, not re-implemented: `signal_engine/indicators.py` supplies `sma` (added for this module — the Minervini template is defined on *simple* MAs, not the engine's EMAs), `atr`, `price_range`, and `rs_line`. The breakpoint detector is the screener's own (it is not an "indicator").

### Files

| File | Role |
|---|---|
| `screener.py` | `VcpScreener` orchestrator (`prepare`/`scan`), `WatchlistRow`, Step-6 ranking. |
| `breakpoint.py` | Pure-numpy Theil–Sen + the two-segment base detector. |
| `gates.py` | Steps 1–3: liquidity + trend template, the RS metric, the contraction pre-filter. |
| `finetune.py` | Step 5: telescope-from-base_length, strict tightness, base-scoped dry-up, pivot geometry. |
| `universe.py` | Region / currency / benchmark / actionability / FX seams. |
| `db.py` | SQLite persistence (house pattern: one `_COLUMNS` source, forward migration). |
| `output.py` | CSV writer + console table. |
| `__main__.py` | CLI entry point. |

---

## The pipeline

Ordering is **cost-driven**: cheapest and most-eliminative gates first, the expensive optimisation last, base-dependent refinement after the base is located. Everything is evaluated as of `prev_date` (see *Lookahead discipline*).

### Step 1 — Liquidity & structural gates (cheap, base-independent)

- **Liquidity**: 20-day **median** of close×volume (robust to a single spike), converted to the reference currency and compared against a floor; plus a native-currency price floor.
- **Minervini trend template** (on *simple* MAs): `close > SMA50 > SMA150 > SMA200`, `SMA200` rising over ~1 month, price ≥ 25% above its 52-week low and within 25% of its 52-week high.

### Step 2 — Region-aware relative strength (cross-sectional)

A blended trailing **relative** return is computed from the RS line (`close / home-benchmark`, so it is out/under-performance, benchmark-neutralised), then **percentile-ranked cross-sectionally within the home market**. US names rank against `^GSPC`; an EU name would rank against a regional index, never `^GSPC`. Names in the top `(100 − rs_rank_min)` percentile pass.

### Step 3 — Loose contraction pre-filter (optional; default off)

A cheap, scale-free throttle — `ATR20 / ATR100 < threshold`, optionally plus a permissive trailing volume dry-up — that culls names *not contracting at all* before the argmax is paid. It is a hard gate on the **raw** window, so it is kept deliberately loose (a tight gate here could cull a name whose base, once located, would pass). It starts **disabled**: the pipeline runs 1 → 2 → 4 → 5, and Step 3 is enabled only if the post-Step-2 survivor set makes Step 4 too slow. On the current US universe, Step 2 leaves ~85 survivors/day, so the argmax is cheap and Step 3 is not needed yet.

### Step 4 — Breakpoint base detector (the expensive part)

A **two-segment piecewise-linear fit** with an optimised breakpoint (knot) over a ~200-day window, on **log price** (so the left slope is a %/day growth rate comparable across names and price levels), using **robust Theil–Sen** regression (the median of all pairwise slopes — one gap or spike cannot flip the slope the way it can with OLS). Candidate knots sit so the base is 30–170 bars old.

A knot is **eligible** when its right (base) leg is flat (`|slope| ≤ flat_right_max`), its left leg genuinely advanced (`slope > 0`, which folds in the prior-uptrend prerequisite — a name with no advance has no eligible knot), and the base length is in range. Among eligible knots the detector selects the one that **minimises the two-segment residual SSE**.

> **Design note — why min-SSE, not a literal "maximise left slope".** The brief specifies "maximise left-leg slope subject to a near-flat right leg." Taken literally that is degenerate: for a clean prior advance the left-leg slope is nearly identical wherever the knot sits inside the advance, so maximising it lets noise decide the knot — and Theil–Sen's own robustness lets a base that *swallows the tail of the advance* still read as flat (the flat majority dominates the median). Minimising the total residual is the classic single-breakpoint least-squares criterion and **pins the knot at the true regime change**: a base that eats advancing bars carries a large right-leg residual and loses. The intended "steep left, flat right" VCP shape is exactly what this selects — the flat-right constraint and the `left_slope > 0` requirement keep the brief's intent, while SSE does the pinning the raw slope-max cannot. This is the one place the implementation reasons past the brief's literal wording; the brief's own "a steep left leg with a poor fit is not a clean leg" points the same way.

It emits `base_start`, `base_length`, both slopes, both R², and a **breakpoint jitter** (the base re-located on windows ending 1–2 bars earlier; a large shift flags the knot as noise).

### Step 5 — Base-dependent finetune (needs the located base)

The windows here are **nested sub-segments of the actual base** (`base_length`), not fixed constants — that is the whole point of locating the base first.

- **Telescoping ratios with the ordering constraint** `r(w1,w2) ≤ r(w2,w3) ≤ r(w3,w4)` on windows = `telescope_fractions × base_length` (default ⅛, ¼, ½, 1). An ordering, never a sum: stacking raw nested ranges is a tautology; the signal is in the ratios *between* adjacent scales, which are not automatically ordered.
- **Strict-persistence tightness**: **every** bar in the final window ranges ≤ `tightness_band_pct` of its close — not an averaged band. One violent day fails the gate. *(Interpretation choice: this measures each bar's intraday high-low range. An alternative "narrow horizontal band" reading would test close-to-close containment; the per-bar reading is the stricter one and is what v1 ships — see Open items.)*
- **Base-scoped volume dry-up**: average down-day volume in the late half of the base ÷ the early half. The base-scoped counterpart to the crude Step-3 trailing version. A full per-pullback-leg version is deferred; this late-vs-early split is the v1 proxy and is a **diagnostic value by default** (gated only if `gate_per_contraction_dryup` is on).
- **Pivot geometry**: distance below the base pivot, final-contraction depth, and base-length sanity. Depth is normalised on **pre-contraction ATR100** (the ATR100 at the base's first bar) — never in-base volatility, which would be circular.

### Step 6 — Ranking overlay (a sort, never a gate)

Survivors are sorted by `rank_score` (v1 = `rs_rank`). Later this can become a triple-barrier model probability. Momentum/RSI level, if ever wanted, belongs here — never as an eliminative gate upstream.

---

## Lookahead discipline

- `scan()` evaluates as of **`prev_date`** — the last completed trading bar ≤ the requested `as_of_date` — and reads only `.iloc[-1]` of the sliced series, so a Day-D close is never seen before it is revealed. For a live EOD run after the close, `prev_date` is today; for an intraday run, pass `--as-of` = yesterday.
- `min_bars` is the **max** of the component requirements, never the sum: `SMA200 + ~1-month slope (≈221)`, breakpoint window (~200), ATR100 (100) → **221** on the defaults.
- Per-name slicing resolves `prev_date` from each name's own data, so a name that did not trade on `as_of_date` still evaluates on its own most-recent completed bar — the seam a per-exchange calendar would later formalise.

---

## US-only in v1; EU as a seam

The cache is **US-only** today (US tickers + `^GSPC`); there is no EU OHLCV, no EU benchmark, no FX feed, and no exchange-calendar library. So the design's EU data layer (§5) has nothing to run against yet. Rather than scatter "everything is US / `^GSPC` / USD" through the pipeline, every region-dependent decision funnels through `universe.py`:

- **Home market** and **currency** are derived from the Yahoo suffix (`.AS` → Euronext Amsterdam/EUR, `.L` → LSE/GBP, …); an unrecognised suffix defaults to **US** (the conservative, actionable default).
- **Benchmark** is region-aware (`US → ^GSPC`, EU → a STOXX placeholder not yet cached). A missing benchmark degrades that region to "unranked" rather than crashing.
- **Actionability**: only US is actionable in v1; EU names flow through but are flagged `actionable=False` (watchlist-only until an EU execution path and its TOB/tax handling exist).
- **FX normalisation** of the liquidity gate uses a **static** `fx_rates` map in config, with the reference currency set to **EUR** (the owner's home currency). For an all-US universe this is a single scalar on the threshold and changes no relative ordering — it exists so the floor is read in the currency risk is measured in, and so the EU seam is already wired. Range/ATR ratios are scale-free and unaffected. A live FX feed is a deferred data-layer item; when it lands, only `universe.fx_to_reference` changes.

When EU OHLCV, an EU benchmark, an FX feed, and per-exchange calendars are added, `universe.py` is the file that changes — the gates and the orchestrator do not.

---

## Calibration (this is a proving ground)

The v1 thresholds in `config.yaml → screener:` are **starting points, not tuned values** — the design anchors thresholds to observed distributions, and this module logs every gate's value (even on rejects) for exactly that. On the current US universe the daily funnel looks like:

```
prepared ≈ 2125  →  Step 1 (liquidity+trend) ≈ 285  →  Step 2 (RS≥70) ≈ 85
                 →  Step 4 (base located) ≈ 50       →  Step 5 (telescope+tightness) ≈ 0
```

The two Step-5 hard gates are the live calibration surface. Observed on located bases: telescope ordering passes ~¼ of the time, and the worst single-bar range in the final window is typically **5–11%** — so the default `tightness_band_pct = 4.0` (every bar ≤ 4%) is very demanding and admits almost nothing on a given day. That is design-faithful (strict hard gates), but to populate the watchlist while calibrating, either raise `tightness_band_pct`, or set `gate_telescope` / `gate_tightness` to `false` to keep them as diagnostics and let the RS-ranked list through. With both as diagnostics the same data yields ~17 ranked S&P-500 names with every field populated.

---

## Open items (design brief §8, as resolved in v1)

1. **Step 3 in v1?** Built but **default-off**; a pure speed throttle, enabled only when survivor counts make Step 4 slow (they do not yet).
2. **ATR-ratio threshold** — default `0.85` (loose); calibrate against the logged `atr20_atr100` distribution.
3. **Telescope sub-window split** — geometric fractions of `base_length`, default ⅛/¼/½/1 (`telescope_fractions`), floored at `telescope_min_window`.
4. **Reference currency** — **EUR**, with a static `fx_rates` map (placeholder for a live feed).
5. **Tightness interpretation** — ships as per-bar intraday-range persistence; the "narrow horizontal band" (close-containment) reading is the alternative if preferred.

**Deferred:** promoting any screener metric into an executable WF gate; triple-barrier probability as the ranking key; full per-pullback-leg dry-up; the actual EU data layer (OHLCV, benchmark, FX feed, per-exchange calendars).

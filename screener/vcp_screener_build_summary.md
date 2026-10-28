# VCP Screener — Build Summary & Findings

**Date:** 2026-10-19
**Scope built:** v1 of the standalone screener from `screener/vcp_screener_design.md`.
**Status:** Complete, tested end-to-end, documented. Four decisions below need your sign-off.
**Reference:** architecture & calibration detail in `screener/vcp_screener.md`; this is the build report.

---

## 1. What was built

A standalone `screener/` module — a once-daily VCP watchlist generator. It is **not** a WF strategy and never enters the WF hot loop. It mirrors the signal engine's two-phase `prepare()/scan()` shape and reuses `signal_engine/indicators.py` for its indicator math (no parallel re-implementation).

| File | Role |
|---|---|
| `screener/screener.py` | `VcpScreener` orchestrator (`prepare`/`scan`), `WatchlistRow`, Step-6 ranking. |
| `screener/breakpoint.py` | Pure-numpy Theil–Sen + the two-segment base detector. |
| `screener/gates.py` | Steps 1–3: liquidity + Minervini trend template, RS metric, contraction pre-filter. |
| `screener/finetune.py` | Step 5: telescope-from-`base_length`, strict tightness, base-scoped dry-up, pivot geometry. |
| `screener/universe.py` | Region / currency / benchmark / actionability / FX seams. |
| `screener/db.py` | SQLite persistence (house pattern: one `_COLUMNS` source, forward migration). |
| `screener/output.py` | CSV writer + console table. |
| `screener/__main__.py` | CLI entry point. |
| `screener/vcp_screener.md` | Narrative module documentation. |

**Also touched:** added a shared `sma()` to `signal_engine/indicators.py` (Minervini's template is on *simple* MAs, not the engine's EMAs — additive, nothing else uses it); added a `screener:` block to `config.yaml`.

The full pipeline runs 1 → 2 → (3 off) → 4 → 5 → 6 with lookahead discipline (`prev_date`, `min_bars` = max = 221). Output goes to SQLite (`data/screener.db`, append-only history for a future dashboard), a timestamped CSV (`reports/vcp_watchlist_<scan_date>.csv`), and a console table.

---

## 2. Scope decisions (from the clarifying questions)

- **US-only, with EU as a seam.** The cache is US-only (~2,125 US tickers + `^GSPC`); there is no EU OHLCV, no EU/STOXX benchmark, no FX feed, and no exchange-calendar library (env has only numpy/pandas/pyarrow). So every region-dependent decision funnels through `universe.py` — suffix→market/currency/benchmark/actionability, plus FX. EU names flow through but are flagged `actionable=False`. When EU data lands, `universe.py` is the only file that changes.
- **Reference currency = EUR**, via a static `fx_rates` map in config (USD→0.92 placeholder). On an all-US universe this is a single scalar on the liquidity floor and changes no relative ordering — it exists only to read the floor in your home currency and to pre-wire the EU seam. A live FX feed is deferred.
- **Output = SQLite + CSV + console.** SQLite is the queryable history your planned dashboard will read (same way the Report Generator reads `signals.db`/`wf_sim.db`); CSV is per-run review/calibration export.

---

## 3. Verification done

- **Theil–Sen** returns the correct slope under an injected outlier (2.0 with a spike present).
- **Breakpoint detector** pins a synthetic 120-bar advance → 60-bar base at `base_length` 61; rejects a pure downtrend and a no-advance series.
- **Full funnel** runs over 2,125 US names in ~37 s.
- **SQLite** init / save / read-back / idempotent migration all verified; booleans stored 0/1, `actionable=1` for US.
- **IDE diagnostics** clean across all new files; all modules byte-compile.

---

## 4. Findings

### 4.1 The daily funnel (current US universe, default config)

```
prepared ≈ 2125
  → Step 1  liquidity + trend template   ≈ 285
  → Step 2  RS percentile rank ≥ 70       ≈ 85
  → Step 4  base located                  ≈ 50
  → Step 5  telescope + tightness         ≈ 0
```

The funnel is healthy and the drop-offs are sensible (the largest Step-1 cut is `close < SMA50`, i.e. names not in an uptrend). Step 2 leaves ~85 survivors/day, so the breakpoint argmax is cheap and **Step 3 is not needed** (built, default-off).

### 4.2 The default watchlist is empty — by design, not a bug

The two Step-5 hard gates reject all ~50 located bases:
- **Telescope ordering** (progressive contraction `r1 ≤ r2 ≤ r3`) passes ~¼ of the time.
- **Strict tightness** (`tightness_band_pct = 4.0` — *every* bar in the final window ranges ≤ 4% of close) is very demanding: observed worst single-bar ranges on located bases are typically **5–11%**.

This is design-faithful (strict hard gates, conservative v1), and the module logs every gate's value even on rejects so you can calibrate from observed distributions. **Relaxing the two Step-5 gates to diagnostic-only** (`gate_telescope: false`, `gate_tightness: false`) immediately yields ~17 ranked S&P-500 names with every field populated — confirming Steps 4–6, ranking, CSV, and DB all work on real rows. Example top of that list:

```
 1 AMD   RS=93.9 baseLen=107 Lslope=0.0052 Lr2=0.42 tele=True  tight=False(worst 6.85%) pivot%=17.7
 2 APA   RS=92.7 baseLen=154 Lslope=0.0062 Lr2=0.89 tele=False tight=False(worst 5.54%) pivot%=0.56
 3 DDOG  RS=90.2 baseLen=113 Lslope=0.0003 Lr2=0.02 tele=False tight=False(worst 10.3%) pivot%=12.9
```

### 4.3 Breakpoint detector: one deliberate deviation from the brief

The brief specifies *"maximise left-leg slope subject to a near-flat right leg."* Taken literally this is **degenerate**: for a clean prior advance the left-leg slope is nearly identical wherever the knot sits inside the advance, so maximising it lets noise decide the knot — and Theil–Sen's robustness lets a base that *swallows the tail of the advance* still read as flat (the flat majority dominates the median slope). I therefore select the knot by the classic **minimum two-segment residual SSE**, keeping your flat-right constraint and a `left_slope > 0` requirement. Min-SSE pins the knot at the true regime change; the intended "steep left, flat right" VCP shape is exactly what it selects. (A first implementation using literal slope-max put the knot 27 bars too early on the synthetic test; min-SSE fixed it to 61 vs 60.) Full rationale in `screener/vcp_screener.md` → "Design note".

---

## 5. Decisions needed from you

1. **Breakpoint objective** — confirm min-SSE (§4.3) is acceptable, or ask for the brief's literal slope-max.
2. **Tightness interpretation** — ships as per-bar **intraday high-low range** persistence. The alternative is close-to-close **containment** in a horizontal band. Which did you mean?
3. **Default strictness** — keep the strict, empty-by-default gates (calibrate later from logged diagnostics), or want a pragmatic starting `tightness_band_pct` / telescope-as-diagnostic so the watchlist is populated out of the box?
4. **FX** — EUR reference with a static rate map is fine for now; confirm you don't want a live feed in v1.

---

## 6. Open items (design brief §8, as resolved in v1)

| # | Item | v1 resolution |
|---|---|---|
| 1 | Step 3 in v1? | Built, **default-off**; a speed throttle, not needed at current survivor counts. |
| 2 | ATR-ratio threshold | Default `0.85` (loose); calibrate from the logged `atr20_atr100` distribution. |
| 3 | Telescope sub-window split | Geometric fractions of `base_length`, default ⅛/¼/½/1 (`telescope_fractions`). |
| 4 | Reference currency | **EUR**, static `fx_rates` map. |
| 5 | Tightness reading | Per-bar intraday range (see decision #2). |

**Deferred:** promoting any screener metric into an executable WF gate; triple-barrier probability as the ranking key; full per-pullback-leg dry-up (v1 uses a late-vs-early-half proxy, diagnostic-only); the actual EU data layer (OHLCV, benchmark, FX feed, per-exchange calendars).

---

## 7. How to run

```bash
python -m screener                     # full watchlist
python -m screener AAPL MSFT NVDA      # specific tickers
python -m screener --as-of 2026-06-30  # as of a past completed trading day
python -m screener --no-db             # CSV + console only
python -m screener --limit 25          # print top N (CSV/DB still get everything)
```

Config lives in `config.yaml → screener:`. Logs: `logs/screener_YYYY-MM-DD.jsonl` (INFO funnel summary per run; DEBUG = every rejected name with its gate values, for calibration).

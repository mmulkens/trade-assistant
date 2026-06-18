# Report Generator

The Report Generator is a separate, on-demand module that reads from SQLite (and the Parquet OHLCV cache) and produces human-readable outputs. It never connects to IBKR or the live bot. It serves three purposes: a per-trade **trading diary** for performance review, a **portfolio summary** snapshot, and an annual **tax export** for compliance.

```
                 ┌──────────────────────────────────────────────┐
   --source live │ risk.db   → risk_positions  (the live bot)    │
   --source sim  │ wf_sim.db → wf_positions    (walk-forward)    │
                 └──────────────────────┬───────────────────────┘
                                        ▼
                                   loader.py            ← normalizes BOTH schemas
                                        │                 into one Trade dataclass
                       ┌────────────────┼────────────────┐
                       ▼                ▼                ▼
                   diary.py        portfolio.py        tax.py
                       │                │                │
                  replay.py  ◄──────────┘                │   (replay = current stop
                       │     (trail line, peak, window)  │    + current risk per pos)
                       ▼                                 ▼
                  charts.py                          tax_<year>.csv
            (Plotly annotated HTML)          portfolio_summary.html
              trade_<TICKER>_<date>.html
```

The whole module reads only — no writes to any trade database, no IBKR, no live connection (RG-08, RG-09). Output goes to `reporting.report_dir` (RG-10).

---

## The two-schema problem (and how it's hidden)

The design doc claimed `wf_positions` was "compatible with the Report Generator without modification." In practice the two position schemas **diverge**, and `wf_positions` is **missing** several fields the diary wants:

| Need | `risk_positions` (live) | `wf_positions` (sim) |
|---|---|---|
| column naming | `opened_at` / `closed_at` / `close_price` / `close_reason` | `entry_date` / `exit_date` / `exit_price` / `exit_reason` |
| peak_price | stored | **missing** → replayed |
| trail progression | only final stop | only final stop → replayed |
| target_price | stored | **missing** → recomputed |
| isin | stored (IBKR) | **missing** → pseudo-ISIN |

Rather than scatter `if source == 'live'` through the chart/diary/tax code, **`loader.py` normalizes every row into a single `Trade` dataclass.** Downstream modules only ever see a `Trade`; they neither know nor care which database it came from.

### Reconstructed fields

- **`target_price` (sim):** recomputed with the Signal Engine's geometry — `entry + min_rr_ratio × initial_risk_per_share`.
- **`isin` (sim):** a deterministic pseudo-ISIN `WF-ISIN-<ticker zero-padded to 6>` (e.g. `AAPL → WF-ISIN-00AAPL`). The `WF-` prefix makes it obvious in any export that the row is simulated, never a real taxable event.
- **`peak_price` / trail progression:** not in the loader at all — reconstructed by `replay.py` (below).

### The initial-stop subtlety

The chart annotates the **initial** stop, but the trail mutates the stop over the trade's life. The stored `stop_price` is therefore the *final* trailed stop, not the entry stop. The loader recovers the initial stop from immutable fields:

- **sim:** `wf_positions.risk_amount` is written once at open and never updated (the runner only advances `stop_price`), so `initial_stop = entry − risk_amount / shares`.
- **live:** `risk_positions.stop_price / risk_per_share / risk_amount` are all trailed, but `position_risk_pct` and `portfolio_value_at_open` are not, so `initial_risk = position_risk_pct/100 × portfolio_value_at_open` and `initial_stop = entry − initial_risk/shares`.

---

## Trail replay — one code path, zero drift

RG-02 requires the chart to show "trail stop progression," but no schema stores the day-by-day trail path. `replay.py` reconstructs it by **replaying the trade over its cached OHLCV bars** — and it drives the *exact same* code the simulator uses, so the chart can never disagree with what actually happened.

That shared code is `walk_forward/driver.advance_one_bar()`, extracted from the runner's inline per-bar loop specifically so both consumers call it:

```
walk_forward/driver.advance_one_bar()      ← the ONE per-bar orchestration
   │   1. update running peak (highest CLOSE since entry)
   │   2. compute ATR14 on truncated history (no lookahead)
   │   3. call SimPositionManager.evaluate()  (which calls utils/pm_math)
   ├──────────────► walk_forward/runner.py     (the simulation)
   └──────────────► report_generator/replay.py (the chart)
```

There are two layers of trail logic and both are now shared:

- **Layer 1 — primitives** (`utils/pm_math.py`): cost floor, volatility bucket, ATR multiplier, trail level, active stop, trigger test.
- **Layer 2 — orchestration** (`walk_forward/driver.py`): how those primitives are fed (peak-from-close, ATR source, evaluate ordering).

`replay.py` passes `signal_queue=[]` so the time-exit gate can never fire during a replay — it only ever advances the trail. The true exit comes from the database, not the replay. Everything is parameterized from `config.yaml`; changing a trail tunable moves the simulation and the diary chart together.

---

## What each report contains

### Per-trade diary (`diary.py`, RG-01/02/03)
A self-contained HTML page per trade. The chart is a **2-panel** Plotly figure:
- **Price panel:** candlesticks, entry/exit markers, initial-stop / cost-floor / target levels, the reconstructed stepped trail line, an **ATR trail band** (the envelope between the running peak and `peak − multiplier×ATR` the trail rides), the trail-trigger marker, the peak-high marker, and **market-regime background shading** (strong_bull / weak_bull / bear, classified from the benchmark exactly as `engine._market_regime` does).
- **Market Regime (MACD) panel:** the regime-gate MACD **signal line** on the stock's daily **low** (`macd_regime_fast`/`slow`/`signal`, default 3/21/3) + zero line. Same indicator (`ind.macd_low_signal`) the engine's regime gate uses (see `walk_forward/sim_results/benchmark_exit_signal.md`).

> Plotly gotcha: on a `make_subplots` figure, `add_vrect`/`add_hline` with `row=`/`col=` only render if that row **already has a trace** — so all regime/zero-line shading is applied *after* the traces are added, not before (otherwise it silently no-ops).
- **Signal metadata:** strategy, conviction, liquidity, run_type, ISIN.
- **Timeline:** entry → trail trigger → exit, hold in trading days, peak high.
- **Financials:** prices, shares, initial/final stop, gross P&L, costs, net P&L.
- **R multiple:** planned (`min_rr_ratio`) vs achieved (net R = `net_pnl / risk_amount`, and gross price-R).
- **Exit narrative:** reason, bot/manual, gap-filled flag, optional note.

### Portfolio summary (`portfolio.py`, RG-04)
A snapshot of current state:
- Open positions with current price (latest cached close), unrealised P&L, **current trailed stop** and trail status (recovered via `replay.py`).
- Running open-risk % vs the `max_open_risk_pct` ceiling, with headroom.
- Closed-trade stats: count, win rate, average net R, gross & net P&L (current calendar year for live; whole run for sim).
- Daily loss-limit status (live only — read from the Risk Layer state).

### Annual tax export (`tax.py`, RG-05/06/07)
One CSV per calendar year, filtered on the **exit** year (the taxable event):
- Per position: ISIN, instrument, open/close date, quantity, entry/exit price, gross P&L, actual costs (entry+exit commissions), net P&L.
- A final **aggregate row**: total gross, total costs, total net.

### Trade book (`book.py`)
`book` renders an entire run into one self-contained folder `reports/<run>/`:
- `index.html` — the **overview page**:
  - A 3-panel figure: **equity curve** with entry ▲ / exit ▼ markers and a normalized **buy-&-hold benchmark** overlay; a clean **drawdown / underwater** line; a **benchmark Market Regime** panel (MACD signal on ^GSPC daily low + zero, with **orange shading where signal < 0** = entries-halted) — all green/amber/red regime-shaded.
  - A **trade timeline** — lane-packed swimlanes (non-overlapping trades share a lane), bars green/red by outcome, regime-shaded.
  - **R-multiple distribution** histogram (0.5R bins) and **net P&L by month** bars.
  - **Performance** and **Cost Analysis** cards (gross→net, total costs, turnover, cost % of turnover, costs as % of gross), plus open-at-end positions.
  - A **sortable trade-history table** (click any header) with a chronological sequence id, alternating row shading, and rich columns (strategy, conviction, shares, gross, costs, net, R, exit reason); every ticker links to its diary.
- `trade_<TICKER>_<entry>.html` — one diary per trade, generated **in parallel** with a process pool (`--workers`, default `min(8, cpu)`). ~90 diaries render in ~8s.

Cost note: the sim models only Belgian TOB (`costs.tob_pct`, 0.35%/side → 0.70% round-trip on notional). IBKR commissions and slippage are not modelled, so live costs run higher. On a typical 80-trade run this TOB alone is ~21% of gross profit — surfaced in the Cost Analysis card.

---

## CLI

```bash
python -m report_generator trade <TICKER> <ENTRY_DATE> [--source sim|live] [--run-id ID]
python -m report_generator summary                      [--source sim|live] [--run-id ID]
python -m report_generator tax <YEAR>                   [--source sim|live] [--run-id ID]
python -m report_generator book                         [--source sim] [--run-id ID] [--workers N]
```

- `--source` defaults to `live` (the live bot's `risk.db`); `sim` reads `wf_sim.db`.
- `--run-id` applies to `sim` only; omit it to use the **latest** run.

Examples:
```bash
python -m report_generator trade AEVA 2025-06-02 --source sim
python -m report_generator summary --source sim
python -m report_generator tax 2025 --source sim
```

---

## What it does NOT do

- **No live connection** — reads SQLite + Parquet only; never touches IBKR or the running bot (RG-09).
- **No real-time generation** — all reports are on demand (RG-08).
- **No writes to trade databases** — output is HTML/CSV files in `reporting.report_dir` only.
- **No independent trail math** — the trail line is always the shared `walk_forward.driver` path, never a reimplementation.
- **Tax export for sim is not compliant** — pseudo-ISINs make it a format preview, not a real return.

---

## Files

- `loader.py` — `Trade` dataclass; normalized live/sim access; pseudo-ISIN; initial-stop recovery (from `wf_signals`); run selection.
- `replay.py` — trail/peak/window reconstruction (incl. ATR band series) via the shared `walk_forward.driver`.
- `charts.py` — per-trade 2-panel Plotly figure (price + ATR), regime shading.
- `equity.py` — overview charts: equity/drawdown/benchmark figure, R-histogram, monthly P&L.
- `stats.py` — shared aggregate stats: `closed_stats`, `cost_analysis`.
- `diary.py` — per-trade HTML assembly + derived metrics.
- `portfolio.py` — portfolio summary HTML.
- `book.py` — full-run trade book: parallel diaries + overview index.
- `tax.py` — annual CSV export.
- `__main__.py` — CLI (argparse).

## Config (`config.yaml` → `reporting`)

```yaml
reporting:
  report_dir: './reports'        # output directory for HTML/CSV
  chart_context_bars: 20         # OHLCV bars shown before entry / after exit
```
Data sources are derived, not configured: `--source live` → `risk.db_path`; `--source sim` → `walk_forward.wf_db_path`.

## Dependencies

Adds **Plotly** (`pip install plotly`) for interactive HTML charts. pandas is already a project dependency (used here for the tax CSV and OHLCV handling).
```

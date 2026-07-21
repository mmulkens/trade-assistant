# Signal Engine

The Signal Engine is the second component in the Trade Assistant pipeline. It runs once per trading day, scans the full EU equity watchlist, and identifies stocks that have set up a high-quality entry condition. For every qualifying stock it emits a structured **Signal** — a precise set of trade parameters that the downstream Risk Layer uses to decide whether and how to place an order.

```
Data Fetcher  ──►  Signal Engine  ──►  Risk Layer  ──►  Order Executor  ──►  Position Manager
(Parquet cache)   (this module)
```

---

## What it produces

A Signal is not a recommendation to buy. It is a statement that, *as of today's close*, a particular stock satisfies a defined set of technical conditions. The Risk Layer still applies portfolio-level checks (position sizing, open risk limits) before any order is placed.

Each Signal contains:

| Field | Description |
|---|---|
| `ticker` | Yahoo Finance ticker, e.g. `ASML.AS` |
| `entry_price` | Today's closing price — the intended entry level |
| `stop_price` | The technical stop loss, fixed at signal time |
| `target_price` | The minimum acceptable target (2:1 reward:risk) |
| `signal_type` | `pullback`, `breakout`, `vcp_prebreakout`, `vcp_breakout` (or `pullback+…` combinations) |
| `conviction` | `standard` or `elevated` |
| `liquidity_class` | `liquid` or `thin` — affects order type downstream |
| `stop_capped` | `True` if the hard cap was applied to the stop distance |
| `strategy_a_fired` | Whether the EMA Pullback strategy triggered |
| `strategy_b_fired` | Whether the 50-Day Breakout strategy triggered |
| `strategy_c_fired` | Whether the VCP Pre-Breakout strategy triggered |
| `strategy_d_fired` | Whether the VCP Breakout strategy triggered |
| `near_52wk_high` | Whether price is within 5% of its 52-week high (diagnostic only) |
| `market_regime` | `bull` or `bear` at the time of the scan |
| `rs_value` | Stock price divided by the ^STOXX50E benchmark price |
| `earnings_flag` | `None` — stub until IBKR fundamental data is wired up |

---

## How to run

```bash
# Scan the full watchlist (from config.yaml)
python -m signal_engine

# Scan specific tickers only
python -m signal_engine ASML.AS SIE.DE ALV.DE

# Custom config file
python -m signal_engine --config /path/to/config.yaml
```

Results are printed to the terminal and saved to `./data/signals.db` (SQLite).  
Detailed logs go to `./logs/signal_engine_YYYY-MM-DD.jsonl` (JSON-lines).

---

## Full evaluation pipeline

For every scan run, the engine works through the following steps in order.

### Step 1 — Market regime check

Before looking at any individual stock, the engine checks the health of the broad market by loading the ^STOXX50E index from the cache and comparing its closing price to its 200-period EMA.

- **Bull** (`close ≥ EMA200`): scan proceeds.
- **Bear** (`close < EMA200`): the entire scan is aborted and zero signals are returned.

**Why this matters:** individual stock setups — even technically perfect ones — have significantly lower follow-through probability when the broad market is in a downtrend. This is a hard gate, not a soft filter.

---

### Step 2 — General trend filters (applied to every ticker, before any strategy)

These two checks run before either strategy is evaluated. A ticker that fails either filter is skipped entirely, regardless of what the strategies would say.

#### Guard A — EMA chain alignment

```
EMA21 > EMA50 > EMA100 > EMA200
```

All four exponential moving averages must be in descending order from fastest to slowest. This confirms the stock is in a multi-timeframe uptrend. The EMA21 is the most sensitive of the four — it turns negative (below EMA50) in a downtrending stock well before the slower averages catch up. This makes it an early-warning gate.

**Why this applies to breakouts too:** a stock can technically close above its 50-day high while its EMAs are still in a downtrend alignment — for example, after a sharp drop followed by a single strong recovery bar. That is not the setup we want. The EMA chain check ensures any breakout or pullback signal is in the context of a genuine multi-week uptrend.

#### Guard B — Freefall rejection

```
(highest high of last 20 bars − close) / highest high  ≤  30%
```

If the stock is more than 30% below its 20-day high, it is in a freefall. Because EMAs are lagging indicators, a stock in freefall can still pass Guard A for several bars while the slower EMAs gradually catch up to the new price reality. Guard B closes this window by directly measuring recent price deterioration.

---

### Step 3 — Strategy evaluation (OR logic)

The active strategies (A, B, C, D — set by `active_strategies` in config) are each evaluated independently. A signal fires if **any** passes. When more than one fires, the signal is labelled by the **most specific** strategy that matched: Strategy D (VCP breakout) supersedes B (plain breakout), and C (VCP pre-breakout) is reported over A (pullback). An A+B co-fire — a pullback coinciding with a breakout — is rare and triggers the elevated conviction annotation.

---

## Strategy A — EMA Pullback

**The idea:** buy a strong uptrending stock at a natural support level, catching the earliest sign that sellers are exhausted.

All four conditions must be true on the same bar.

### Condition 1 — Price above EMA50

```
close > EMA50
```

The Guard A chain already confirms EMA21 > EMA50. This additional check ensures *price itself* has not broken below the medium-term trend line. A stock where EMA21 > EMA50 but price has dropped below EMA50 is structurally weakening.

### Condition 2 — EMA21 touch or recovery

This is the precise definition of a "pullback to the 21 EMA". Two cases are accepted:

**Case A — Same-bar wick rejection:**
```
today.low  ≤  EMA21
today.close  >  EMA21
```
The candle's intraday low touched or pierced the EMA, but the day closed back above it. Classic support-holding behaviour — sellers drove price into the EMA and buyers pushed it back up before the close.

**Case B — Prior-bar breach, today's recovery:**
```
(yesterday.low < EMA21  OR  yesterday.close < EMA21)
AND  today.close > EMA21
```
Price dipped below (or closed below) the EMA on the previous bar. Today it has fully reclaimed the level. A one-day-delayed recovery is equally valid as a setup signal.

**What does NOT qualify:**
- Price approaching the EMA from above without touching it (proximity is not contact)
- Price below the EMA with no recovery candle (that is a breakdown, not a pullback)
- Price below the EMA for two or more bars without reclaiming it

### Condition 3 — MACD histogram "dark red to light red"

The MACD histogram (fast EMA minus slow EMA, minus the signal line) must show a specific three-bar shape:

```
h[-2] < h[-3]    — prior bar: histogram was getting more negative  (prior weakness)
h[-1] > h[-2]    — today: histogram has ticked up                  (first improvement)
h[-1] < 0        — histogram is still negative                     (not yet extended)
```

In plain terms: selling pressure was intensifying, and has now just begun to ease — but momentum has not yet turned positive. This is the earliest possible signal of a rotation from selling to buying interest, and it confirms we are entering at the turning point rather than chasing a move already in progress.

**Why the prior-decline requirement?** Without it, the histogram check could fire on a positive histogram that happens to have ticked up slightly — completely the wrong market condition for a pullback entry. Requiring that the histogram was previously declining confirms there was genuine selling pressure to recover from.

---

## Strategy B — 50-Day Breakout

**The idea:** buy a stock the moment it breaks out to new highs, when institutional money is visibly committing to the move.

All three conditions must be true on the same bar.

### Condition 1 — Fresh breakout above 50-day high

**Price condition:**
```
today.close  >  max(high, prior 50 trading days)
```
Today's close exceeds the highest high of the past 50 trading days (today's bar is excluded from the lookback to avoid look-ahead bias).

**Why 50 days?** A 20-day lookback fires too frequently — too many short-lived false breaks. A 52-week lookback fires too rarely to be useful as a daily scanner. 50 days is the practical balance between signal frequency and conviction.

**Freshness check — this must be the first day of the breakout:**
```
yesterday.close  ≤  max(high, the 50 days ending two days ago)
```
If yesterday's close already exceeded the 50-day high as it stood at yesterday's close, the breakout already fired yesterday. Signalling again today means entering a day (or more) late, after the stock has already moved. This matters for two reasons:

1. The intended entry price has deteriorated — you are chasing.
2. The stop distance inflates: the structural swing low is fixed at the breakout level while the entry price has risen, which pushes the risk percentage higher and causes more signals to hit the hard cap unnecessarily.

The freshness check ensures the engine only signals on day one.

### Condition 2 — MACD line above zero and rising

```
MACD line > 0                          — broad trend momentum is positive
MACD line today > MACD line yesterday  — momentum is currently accelerating
```

The MACD *line* (not histogram) is used here, because it reflects sustained trend direction rather than short-term momentum oscillation. A line above zero means the fast EMA is above the slow EMA — the stock has been trending up for an extended period. A rising line confirms that trend is strengthening on the breakout day.

### Condition 3 — Volume confirmation

```
today.volume  ≥  1.5 ×  avg(volume, last 20 trading days)
```

A breakout without elevated volume is suspect. Volume represents conviction — when institutional money is buying, it shows up in the volume data. A stock that closes above its 50-day high on average or below-average volume is more likely to stall and reverse than to follow through. The 1.5× threshold is the standard from IBD / O'Neil breakout methodology.

---

## Strategies C & D — VCP quality setups

Strategies C and D are higher-quality variants of the breakout trade, built on the **Volatility Contraction Pattern (VCP)** concept: a stock that has advanced sharply and is now digesting that move in a *progressively tightening* base, on drying-up volume, while continuing to lead the market. Both strategies share the **same six-gate VCP quality stack**; they differ only in the *entry trigger*:

- **Strategy C — VCP Pre-Breakout:** enters *inside* the base, just below the pivot. Tighter stop, better R:R, but the base can still fail before it breaks out.
- **Strategy D — VCP Breakout:** enters *on* the confirmed breakout above the pivot, with volume — the same trigger as Strategy B, but gated by the full VCP stack. Every Strategy D signal is also a Strategy B signal; the reverse is not true.

C and D are mutually exclusive on any given bar: C requires price *below* the pivot, D requires it *above*.

### The shared VCP gate stack

All six gates must pass. Gates 1–4 are the classic VCP quality checks; Gates 5–6 were added to reduce false setups and single-bar fragility (see *Refinements* below).

#### Gate 1 — Structure compression (with persistence)

```
structure_compression = range(last 5 bars) / range(last 20 bars)
PASS if structure_compression ≤ 0.33  on every one of the last N bars
```

The terminal squeeze (5-bar range) must be a small fraction of the full consolidation amplitude (20-bar range). A low ratio means the base has tightened into a coil. The **persistence** requirement (default `N = 3`) is a strict AND across the last N consecutive bars — a ticker that dipped under the threshold for the *first time yesterday* no longer counts as "compressed"; it must have held the condition for the whole window.

#### Gate 2 — Accumulation character (with persistence)

```
down_vol_share = Σ volume on down-close days / Σ volume     (over last 20 bars)
PASS if down_vol_share ≤ 0.33  on every one of the last N bars
```

Of all the volume traded during the base, only a small fraction may occur on down-close days (`close < prior close`). This distinguishes accumulation (buyers absorbing supply) from distribution (sellers unloading). Down-close is measured against the *prior close*, not the open, so a day that opens flat and drifts lower is still correctly flagged. Uses the same shared `N` persistence as Gate 1 — though its 20-bar rolling window is already smoother day-to-day, so persistence has a smaller marginal effect here.

#### Gate 3 — Volume dry-up near the pivot

```
pivot_dryup_ratio = avg(volume, recent short window) / avg(volume, long baseline)
PASS if pivot_dryup_ratio ≤ 0.70
```

In the final days before the pivot, volume should dry up — supply has been exhausted and sellers have gone quiet. The long baseline is insensitive to individual volume spikes, so the ratio captures a genuine lull rather than one quiet day.

#### Gate 4 — RS-line leadership (proximity + slope)

```
Proximity:  RS line within rs_52wk_high_pct% (5%) of its own 52-week high
Slope:      least-squares slope of the RS line over the last rs_slope_bars (10) ≥ 0
```

The relative-strength line (stock ÷ benchmark) must be *both* near its own yearly high (the stock is a market leader) *and* not rolling over during the base (leadership is intact, not fading). The slope is a **linear regression** over the full window — see *Refinements*.

#### Gate 5 — Prior advance *(refinement)*

```
ema_spread = (EMA21 − EMA100) / EMA100
PASS if ema_spread ≥ prior_advance_min_spread   (0.15)
```

Neither the EMA chain nor RS proximity distinguishes a genuine sharp advance ("ran 60% in 10 weeks, now pausing") from a slow multi-month grind ("drifted up 8% over 10 months") — both can pass every other gate. VCP theory specifically requires the base to follow a real, relatively recent advance. The `EMA21`-vs-`EMA100` spread measures exactly that. `EMA100` is used as the baseline rather than `EMA200` because it is more recency-sensitive: a `200`-baseline spread would still accept an advance that finished the better part of a year ago and has since gone stale. The `EMA200` variant is logged alongside (`ema_spread_200`) for empirical comparison but does not gate in this pass.

#### Gate 6 — Telescoping contraction *(refinement)*

```
ratio_5_10  = range(5)  / range(10)
ratio_10_20 = range(10) / range(20)
ratio_20_40 = range(20) / range(40)
PASS if ratio_5_10 ≤ ratio_10_20 ≤ ratio_20_40
```

A proper VCP contracts *progressively* — each contraction tighter than the last — not merely a single tight terminal ratio. Gate 1 answers "is the base tight *enough*?"; Gate 6 answers "did it tighten in the right *shape*?" Both are required. The signal is in the **ratios between adjacent scales**, which are not automatically ordered — stacking raw nested ranges (`range(5) ≤ range(10) ≤ …`) would be a mathematical tautology and carry no information. The 5/20 pair reuses Gate 1's windows; the 10/40 pair is added by `telescope_short_bars` / `telescope_long_bars`.

#### Persistence and breakout-bar anchoring

- **Persistence (Gates 1 & 2)** is governed by a single shared parameter, `structure_persistence_days`, so the two gates always tighten together.
- **Breakout-bar exclusion (Strategy D only):** the VCP gates describe the base *preceding* the breakout, so the explosive breakout bar — which expands short-window ranges — is excluded from the volatility/structure gates. In Strategy D, Gates 1, 3, 4 and 6 evaluate as of D‑1 (`iloc[-2]`); Gate 2 (accumulation) keeps its through-breakout anchor (`iloc[-1]`), and Gate 5 uses the current EMAs, consistent with the EMA-chain check. In Strategy C the current bar *is* part of the base, so all gates evaluate on the latest bar.

### Refinements (2026-07)

Four changes were made to the shared stack to reduce parameter fragility (small threshold changes flipping which trades qualify) and false setups slipping through:

1. **Persistence** on Gates 1 & 2 (above) — the original gates evaluated only the most recent bar.
2. **RS slope → linear regression** (Gate 4) — the original slope was a two-point comparison (today vs. N bars ago), which flipped on a single noisy print at either endpoint. It is now the least-squares coefficient over the whole window.
3. **Prior-advance gate** (Gate 5) — new.
4. **Telescoping gate** (Gate 6) — new.

All new windows (10-bar, 40-bar, the N-bar persistence lookback, the 10-bar regression) stay under the existing `min_bars_required` binding constraint of 52 (Strategy C) / 53 (Strategy D), which is a *max* across indicators, not a sum — so the warm-up requirement is unchanged.

---

## Strategy C — VCP Pre-Breakout

**The idea:** enter a high-quality base *before* it breaks out, while price is still coiling just below the pivot. This gives a tighter stop (placed at the structural swing low below the base) and a larger run to the target than chasing the breakout.

On top of the six shared VCP gates, Strategy C adds:

### Trigger 1 — MACD line above zero and rising

Identical to Strategy B's Condition 2 (`MACD line > 0` and rising). A tight base with a *falling* MACD is a distribution pattern, not an accumulation base.

### Trigger 2 — Proximity below the pivot

```
close < pivot                                  (still inside the base — not yet a breakout)
close ≥ pivot × (1 − vcp_proximity_pct/100)    (within 5% below the 50-day pivot)
```

Price must be close enough to the pivot that the setup is *mature* — near resolution. This avoids entering in the middle of a long consolidation, far from the breakout level, where it could take weeks to resolve (or resolve to the downside). A close at or above the pivot is Strategy D's territory, not C's.

---

## Strategy D — VCP Breakout

**The idea:** the same fresh-breakout entry as Strategy B — close above the 50-day high on ≥ 1.5× volume — but only when the base that preceded it passes the full VCP quality stack. Same entry and stop/target geometry as Strategy B; a stricter bar before the signal fires.

On top of the six shared VCP gates, Strategy D adds Strategy B's **breakout trigger**:

### Trigger 1 — Fresh breakout above the 50-day high

Identical to Strategy B's Condition 1, including the freshness check (yesterday's close must not already have exceeded the prior 50-day high — signal only on day one).

### Trigger 2 — Volume confirmation

Identical to Strategy B's Condition 3 (`today.volume ≥ 1.5 × 20-day average`).

**MACD is intentionally absent from Strategy D.** Empirical testing showed it added no signal quality (removing it moved expectancy < 0.04R across four experiments) while blocking valid breakouts where MACD lags the price expansion — the VCP gates already screen for momentum quality through the RS-slope and accumulation checks.

---

## Stop price calculation (3 steps)

The stop is calculated the same way regardless of which strategy fired.

### Step 1 — Structural stop (swing low)

```
structural_stop = min(low, last 10 trading bars)
```

The stop is placed below the most recent swing low — the lowest intraday price of the past 10 bars. The logic: if price undercuts a level that buyers were previously defending, the trade thesis is invalidated.

### Step 2 — ATR floor

```
atr_stop = entry − (1.5 × ATR14)
stop = min(structural_stop, atr_stop)   ← take the lower (wider) of the two
```

If the structural swing low happens to be very close to the entry price, the stop is vulnerable to being triggered by normal daily price noise. The ATR (Average True Range over 14 bars) measures typical daily volatility. Ensuring the stop is at least 1.5×ATR below entry gives the trade enough breathing room to survive routine fluctuations.

Taking the *lower* of the two stops means: whichever level gives more distance from entry — the structural low or the ATR floor — wins. This produces the most defensible stop.

### Step 3 — Hard cap

```
if (entry − stop) / entry  >  8%:
    stop = entry × 0.92
    stop_capped = True
```

No stop may be more than 8% below the entry price. This prevents extreme stop distances on very volatile or thinly traded names from inflating the position risk beyond the 1.5% portfolio cap enforced by the Risk Layer. Signals where the hard cap was applied are flagged with `⚠ CAP` in the terminal output and `stop_capped = True` in the Signal object — they warrant manual review before acting.

---

## Target price

```
risk   = entry − stop
target = entry + (2.0 × risk)
```

The minimum acceptable target is a 2:1 reward-to-risk ratio at the technical level. Note that the Order Executor re-validates this ratio *after* adding transaction costs (0.35% Belgian stock tax per side) before placing any order — a signal that passes the 2:1 technical target may still be rejected if it doesn't clear 2:1 after costs.

---

## Conviction annotation

A signal is marked `elevated` (versus `standard`) when **Strategy A and Strategy B fire on the same ticker** — a pullback into the EMA21 that coincides with a 50-day breakout, two independent confirmations of the same move. This is the one conviction signal that requires the engine's combined cross-strategy view; each strategy otherwise manages its own gates.

`near_52wk_high` is retained as a diagnostic field on the Signal but **no longer drives conviction** — it was found to be inverse-predictive for the breakout strategies (extended stocks at new highs fade more often). VCP setups (Strategies C and D) are always `standard`; only an A+B co-fire elevates.

Conviction is an annotation passed to the Risk Layer and notifications. It does not automatically change position sizing — that decision belongs to the Risk Layer.

---

## Liquidity classification

```
avg_daily_turnover = mean(close × volume,  last 20 trading days)

'thin'   if avg_daily_turnover < €1,000,000
'liquid' otherwise
```

Instruments with thin trading volumes receive different handling downstream: the Order Executor uses limit orders instead of market orders, and the stop order type changes to reduce slippage risk in low-volume names.

---

## Relative strength (RS) annotation

```
rs_value = stock close / ^STOXX50E close   (on matched dates)
```

The RS value is the stock's price divided by the benchmark index price. A rising RS line means the stock is outperforming the index. This is stored as an annotation on every signal — it is not a filter, but it is a useful secondary data point for manual review.

---

## Logging and persistence

**JSON-lines log** (`./logs/signal_engine_YYYY-MM-DD.jsonl`):  
Every fired signal and every skipped ticker is logged with a reason code. The log is the complete audit trail for the daily scan. Skip reasons use the format `component:reason_detail`, e.g. `strategy_a:histogram_not_negative` or `trend_filter:ema_chain_not_aligned`.

**SQLite database** (`./data/signals.db`, table: `signals`):  
Every fired Signal is persisted in full. The database accumulates across all scan runs, making it queryable for historical analysis (e.g. "how many breakout signals fired last month?", "which signals hit the stop cap?").

---

## File structure

```
signal_engine/
├── __main__.py      CLI entry point — wires config, logger, engine, and DB
├── engine.py        SignalEngine orchestrator + Signal dataclass
├── strategy_a.py    Strategy A: EMA Pullback conditions
├── strategy_b.py    Strategy B: 50-Day Breakout conditions
├── strategy_c.py    Strategy C: VCP Pre-Breakout conditions
├── strategy_d.py    Strategy D: VCP Breakout conditions
├── indicators.py    Pure indicator functions: EMA, MACD, ATR, RS line, VCP + telescoping gates
├── ranking.py       Signal ranking (conviction tier, then tightest stop%)
├── db.py            SQLite schema + persistence functions
└── README.md        This file
```

---

## Configuration reference

All parameters live in `config.yaml` under the `signal_engine` section.

| Parameter | Default | Description |
|---|---|---|
| `ema_period` | `21` | EMA period for the Strategy A pullback anchor |
| `breakout_period` | `50` | Lookback bars for the Strategy B highest-high check |
| `near_52wk_high_pct` | `5` | Price must be within this % of its 52-week high for elevated conviction |
| `benchmark` | `^STOXX50E` | Yahoo Finance ticker for the market regime check and RS line |
| `macd_fast` | `12` | MACD fast EMA period |
| `macd_slow` | `26` | MACD slow EMA period |
| `macd_signal_period` | `9` | MACD signal line period |
| `atr_period` | `14` | ATR lookback (Wilder's smoothing) |
| `swing_low_period` | `10` | Bars to look back for the structural stop |
| `stop_atr_multiplier` | `1.5` | ATR floor multiplier for minimum stop distance |
| `stop_hard_cap_pct` | `8.0` | Maximum stop distance as % of entry price |
| `min_rr_ratio` | `2.0` | Minimum reward:risk for the technical target |
| `trend_drawdown_guard_pct` | `30.0` | Guard B: reject if price is more than this % below its recent high |
| `trend_drawdown_period` | `20` | Guard B: bars to look back for the recent high |
| `breakout_volume_multiplier` | `1.5` | Strategy B/D: breakout bar volume must be at least this × 20-day average |
| `liquidity_min_turnover` | `1000000` | Daily price×volume below this → classified as `thin` |
| `liquidity_avg_days` | `20` | Days to average for turnover and volume calculations |
| `db_path` | `./data/signals.db` | SQLite output file path |

### VCP quality gates (Strategies C & D)

| Parameter | Default | Description |
|---|---|---|
| `structure_short_bars` | `5` | Gate 1: terminal-squeeze window (numerator range) |
| `structure_long_bars` | `20` | Gate 1: full-base window (denominator range) |
| `structure_compression_max` | `0.33` | Gate 1: max short/long range ratio |
| `down_vol_bars` | `20` | Gate 2: rolling window for the accumulation-character check |
| `down_vol_share_max` | `0.33` | Gate 2: max fraction of window volume on down-close days |
| `structure_persistence_days` | `3` | Gates 1 & 2: N consecutive bars each gate must hold (strict AND) |
| `pivot_dryup_bars` | `4` | Gate 3: recent window for the supply-exhaustion check |
| `pivot_dryup_baseline_bars` | `20` | Gate 3: long baseline window |
| `pivot_dryup_max` | `0.70` | Gate 3: max recent/baseline volume ratio |
| `rs_52wk_high_pct` | `5` | Gate 4 (+ Strategy B): max % the RS line may sit below its 52-week high |
| `rs_slope_bars` | `10` | Gate 4: regression window for the RS-line slope (must be ≥ 0) |
| `prior_advance_min_spread` | `0.15` | Gate 5: min `(EMA21 − EMA100) / EMA100` spread |
| `telescope_short_bars` | `10` | Gate 6: second range pair, short window |
| `telescope_long_bars` | `40` | Gate 6: second range pair, long window |
| `vcp_proximity_pct` | `5` | Strategy C only: price must be within this % below the pivot |

---

## Stubbed features (pending Phase 2)

| Feature | Current state | Waiting on |
|---|---|---|
| `instrument_id` (IBKR conid) | Returns the ticker string as a placeholder | IBKR API integration |
| `earnings_flag` | Always `None` | IBKR `reqFundamentalData` |
| RS line as a filter | Currently an annotation only — not used to gate signals | Design decision |

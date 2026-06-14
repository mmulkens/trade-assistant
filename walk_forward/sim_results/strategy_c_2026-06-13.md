# Strategy C — VCP Pre-Breakout · Session 2026-06-13 📊

**Universe:** Nasdaq-100 + S&P 500 + Russell 2000 — 2,133 eligible tickers (after min_ticker_days=700 filter)
**Sim period:** 2025-01-02 to 2026-06-12 · **362 trading days (~1.5 years)**
**sim_start** pinned to `2025-01-01` in config (first live trading day: 2025-01-02)

> Previous session (4.7-year runs, universe expansion, EMA guard refactor): see [strategy_c_2026-06-12.md](strategy_c_2026-06-12.md)

---

## 📖 How to read these results

| Column | Definition |
|---|---|
| **Return** | Total portfolio return over the sim period ($100k start). |
| **Max DD** | Largest peak-to-trough drawdown in portfolio value during the run. |
| **Trades** | Closed positions only (open at sim end excluded from all metrics). |
| **Win%** | % of closed trades with positive net P&L. |
| **Expectancy** | Average result per trade in R. `(win% × avg_win_R) + (loss% × avg_loss_R)`. Positive = edge exists. +0.3R means every trade is worth 30% of your risk unit in expected value. |
| **PF** | Profit factor — gross wins divided by gross losses. >1.0 = profitable; 1.5+ = strong. |
| **R** | Risk multiple. Each trade is sized so the distance from entry to stop = 1R of portfolio risk (1.5% here = $1,500 on $100k). A +3R win returned $4,500; a −1R loss cost $1,500. Normalises results across different stock prices and volatilities. |

---

## 🗺️ Overview

| # | run_id | Change vs base | Return | Max DD | Trades | Win% | Expectancy | PF |
|---|--------|----------------|--------|--------|--------|------|------------|----|
| 1 | `5e0ba945` | **Base** | +33.64% | 12.6% | 71 | 50.8% | +0.341R ✅ | 1.57 |
| 2 | `bc07fdc1` | max_open_risk 9%→12% | **+40.15%** | 12.5% | 90 | 52.5% | **+0.366R** ✅ | 1.56 |
| 3 | `0ed7de24` | structure_compression_max 0.35→0.28 | +7.74% | 15.6% | 64 | 42.2% | +0.106R ⚠️ | 1.14 |
| 4 | `420b9afa` | max_open_risk 12%→15% | +14.16% | 22.0% | 106 | 43.4% | +0.123R ⚠️ | 1.14 |
| 5 | `dfb4e7b3` | rs_52wk_high_pct 5%→3% | +20.45% | 13.3% | 85 | 44.7% | +0.281R ⚠️ | 1.25 |
| 6 | `c55ed442` | vcp_proximity_pct 5%→7% | +10.35% | 17.7% | 91 | 45.1% | +0.109R ⚠️ | 1.12 |

**Run 2 remains the best configuration.** All experiments beyond it have degraded results. Run 3 over-filtered via compression; Run 4 over-expanded capacity amplifying cluster losses; Run 5 over-tightened RS leadership and actively removed the strategy's best setups. The 12% cap and 5% RS threshold appear to be the correct calibration.

---

## 1️⃣ Run 1 — Base · `5e0ba945`

### Parameters

| Group | Param | Value |
|---|---|---|
| **Risk** | `max_position_risk_pct` | 1.5% |
| | `max_open_risk_pct` | 9.0% |
| | `min_position_risk_pct` | 0.5% |
| | `stop_hard_cap_pct` | 12.0% |
| | `stop_atr_multiplier` | 2.0 |
| **VCP Gate 1** | `structure_short_bars` | 5 |
| | `structure_long_bars` | 20 |
| | `structure_compression_max` | 0.35 |
| **VCP Gate 2** | `down_vol_bars` | 20 |
| | `down_vol_share_max` | 0.40 |
| **VCP Gate 3** | `pivot_dryup_bars` | 5 |
| | `pivot_dryup_baseline_bars` | 50 |
| | `pivot_dryup_max` | 0.85 |
| **VCP Gate 4** | `rs_52wk_high_pct` | 5% |
| | `rs_slope_bars` | 10 |
| **C-specific** | `vcp_proximity_pct` | 5% |
| **Trail** | `trail_trigger_r` | 1.5R |
| | ATR buckets | low 1.5x, mid 2.0x, high 2.5x |
| **Sim** | `sim_start` | 2025-01-01 |

### Results

| Metric | Value |
|---|---|
| 📈 Return | **+33.64%** ($100,000 to $133,639) |
| 📉 Max Drawdown | 12.6% |
| 🔢 Trades | 65 closed + 6 open at sim end |
| 🎯 Win rate | 50.8% (33W / 32L) |
| 💚 Avg win | +1.81R (avg +$2,817) |
| 🔴 Avg loss | −1.17R (avg −$1,854) |
| ⚡ Expectancy | **+0.341R** ✅ |
| 📊 Profit factor | 1.57 |
| 💰 Gross P&L | wins +$92,959 / losses −$59,321 |
| 📡 Signals fired | 288 total — 71 entered, 81 zero_shares, ~134 below_min_position_size, 2 rejected_gap |
| ⏱️ Avg hold | median 35d (P25: 15d · P75: 76d · Max: 210d) |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| 🏃 trail_stop | 33 (51%) | +$92,959 | +1.81R |
| 🛑 stop_hit | 31 (48%) | −$58,068 | −1.18R |
| ⏳ time_exit | 1 (<1%) | −$1,252 | −0.84R |
| open at end | 6 | — | — |

Trail_stop edges ahead of stop_hit for the first time (51% vs 48%) — the trail is winning the coin flip.

### R Distribution

```
    <−2.0R :   1  #
−2.0 to −1.5R:   1  #
−1.5 to −1.0R:  29  #############################
−1.0 to  0.0R:   1  #
 0.0 to +1.0R:   7  #######
+1.0 to +2.0R:  17  #################
+2.0 to +3.0R:   5  #####
       >+3.0R:   4  ####
```

Only 2 trades breach −1.5R (vs 5 in the 4.7yr base). The core loss band is clean and tight. The single <−2R outlier is NVRI (−3.28R, gap event) — every other loss is within −1.5R.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 7 | 11% |
| 7–30 days | 22 | 34% |
| 30–90 days | 25 | 38% |
| > 90 days | 11 | 17% |

P25: 15d · Median: 35d · P75: 76d · Max: 210d

Long-hold winners (>90d): SPHR +4.57R 99d, CELC +2.48R 103d, NATR +2.24R 101d, BH +1.76R 123d, SENEA +1.74R 91d.

### Gap Analysis

Entry fills always occur at `signal_close × 1.005`. If `bar.low > limit_price` on entry day the signal is `rejected_gap` (2 occurrences this run). The `gap_filled` flag is set on **exits** — when a bar opens at or below the stop, the position fills at `bar.open`.

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| ⚠️ Exit gap-through-stop | 9 (14%) | 56% | +0.12R |
| Normal exits | 56 (86%) | 50% | +0.38R |

A notable improvement vs the 4.7-year base: exit gaps averaged **+0.12R** here (vs −0.21R over the longer period). The 2025–2026 window saw fewer overnight catastrophes — NVRI (−3.28R) is the only severe gap event; the other 8 gap exits were benign or positive.

### 🏆 Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| AEVA | 2025-06-02 | 2025-07-01 | 29 | +5.83R | +$8,266 |
| SPHR | 2025-09-30 | 2026-01-07 | 99 | +4.57R | +$6,428 |
| TERN | 2025-11-25 | 2025-12-18 | 23 | +3.38R | +$5,966 |
| TRS | 2025-07-11 | 2025-09-25 | 76 | +3.29R | +$5,381 |
| CELC | 2025-10-31 | 2026-02-11 | 103 | +2.48R | +$4,065 |

### 💀 Bottom 5 Losers

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$7,405 | Gap, small-cap Russell |
| PM | 2025-06-12 | −1.62R | −$1,483 | Gap |
| MTSI | 2026-01-29 | −1.21R | −$2,527 | Gap |
| JPM | 2025-02-06 | −1.21R | −$1,814 | Normal stop |
| ATLO | 2025-11-17 | −1.21R | −$925 | Normal stop |

Only 3 of the bottom 5 are gap events (vs 5/5 in the 4.7yr run). Normal stop-hits are appearing in the worst-loss list — a sign that gap risk is not dominating the loss profile.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2025-05-05 | 3 | +$2,728 |
| 2026-01-29 | 3 | −$916 |

Only 2 cluster dates across 362 trading days — very low correlation risk. Longest stop-hit streak: **11 trades**.

### 🔬 Key Findings

1. **Best expectancy yet: +0.341R.** Win rate crossed 50% (50.8%) for the first time. The 2025–2026 period has been structurally favourable for VCP pre-breakout setups — more bases completing successfully, fewer macro disruptions cutting them short.

2. **Max drawdown halved vs the 4.7yr run.** 12.6% vs 24.7%. Partly a function of the shorter, more benign period, but the tighter drawdown confirms the strategy does not produce deep holes — losses are frequent (48% stop-hit rate) but small and well-bounded.

3. **Loss control is excellent.** Only 2 trades worse than −1.5R. The ATR trailing stop is doing its job; the loss distribution is nearly a single spike at −1.0R to −1.5R.

4. **Gap risk was benign this period.** Exit gap trades averaged +0.12R (vs −0.21R over 4.7 years). NVRI is the only severe event. This may not hold in a more volatile regime.

5. ⚠️ **Capacity still binding.** 81 zero_shares and ~134 below_min_position_size — only 71 of 288 signals (25%) entered. The 9% aggregate cap and 1.5% per-trade sizing limit concurrent positions to ~6. The 2 rejected_gap signals were bullish gap-ups where we couldn't fill at the limit price.

6. **Trail winning the exit coin flip.** 33 trail_stop vs 31 stop_hit — the first run where trail edges ahead. The 1.5R trigger is locking in profits at the right moment.

7. **Clustering almost absent.** Only 2 dates with 3+ simultaneous entries vs 8 in the 4.7yr run. The shorter window and the tighter open-risk cap naturally throttle correlated exposure.

---

## 🧪 Suggested Next Experiments

| # | Change | Hypothesis | Expected effect | Status |
|---|---|---|---|---|
| 1 | `max_open_risk_pct`: 9% → 12% | More capacity, more trades | Higher return, flat drawdown | ✅ Tested (Run 2) — confirmed. +6.5pp return, drawdown unchanged. |
| 2 | `structure_compression_max`: 0.35 → 0.28 | Stricter terminal squeeze | Fewer but higher-quality setups | ❌ Tested (Run 3) — backfired. Win rate collapsed 52.5%→42.2%, expectancy −0.26R, DD up. Revert to 0.35. |
| 3 | `rs_52wk_high_pct`: 5% → 3% | RS must be very near its own high | Stricter leadership screen | ❌ Tested (Run 5) — backfired. Removed 31 trades that had 58.1% WR and +0.465R avg (better than base). Filters emerging leaders, not laggards. Keep at 5%. |
| 4 | `vcp_proximity_pct`: 5% → 7% | Slightly looser proximity — more valid pre-breakout setups | More trades, test if edge holds | ❌ Tested (Run 6) — backfired. Added 32 trades with 28.1% WR and −0.376R avg. Farther from pivot = not ready. Keep at 5%. |
| 5 | `max_open_risk_pct`: 12% → 15% | More capacity, more trades | Higher return | ❌ Tested (Run 4) — backfired. Win rate 43.4%, DD 22%, cluster losses amplified. 12% is the ceiling. |
| 5 | Limit entries per day to 2 | Reduce correlated cluster exposure | Lower max drawdown | Pending |

---

## 2️⃣ Run 2 — More Capacity · `bc07fdc1` · max_open_risk_pct=12%

**Change vs Run 1:** `max_open_risk_pct` 9% → 12%
**Hypothesis:** The 9% cap was throttling entries — more room lets the same quality signals through.

### Results

| Metric | Value | vs Run 1 |
|---|---|---|
| 📈 Return | **+40.15%** ($100,000 to $140,146) | +6.5pp |
| 📉 Max Drawdown | 12.5% | −0.1pp (flat) |
| 🔢 Trades | 80 closed + 10 open at sim end | +19 |
| 🎯 Win rate | 52.5% (42W / 38L) | +1.7pp |
| 💚 Avg win | +1.76R (avg +$2,670) | −0.05R |
| 🔴 Avg loss | −1.17R (avg −$1,894) | flat |
| ⚡ Expectancy | **+0.366R** ✅ | +0.025R |
| 📊 Profit factor | 1.56 | −0.01 (flat) |
| 💰 Gross P&L | wins +$112,133 / losses −$71,986 | — |
| 📡 Signals fired | 281 total — 90 entered, 56 zero_shares, ~133 below_min_position_size, 2 rejected_gap | |
| ⏱️ Avg hold | median 36d (P25: 15d · P75: 73d · Max: 231d) | +1d |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| 🏃 trail_stop | 42 (53%) | +$112,133 | +1.76R |
| 🛑 stop_hit | 37 (46%) | −$70,698 | −1.18R |
| ⏳ time_exit | 1 (<1%) | −$1,288 | −0.84R |
| open at end | 10 | — | — |

Trail_stop extends its lead: 42 vs 37 stop_hit (53% vs 46%). The extra capacity is channelling into winners, not just adding noise.

### R Distribution

```
    <−2.0R :   1  #
−2.0 to −1.5R:   2  ##
−1.5 to −1.0R:  34  ##################################
−1.0 to  0.0R:   1  #
 0.0 to +1.0R:  11  ###########
+1.0 to +2.0R:  20  ####################
+2.0 to +3.0R:   5  #####
       >+3.0R:   6  ######
```

Shape is clean. The +3R tail grew from 4 to 6 trades — the additional capacity is letting more big runners enter. Core loss band (+34 in −1.5R to −1.0R) is proportionally similar to Run 1.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 8 | 10% |
| 7–30 days | 28 | 35% |
| 30–90 days | 32 | 40% |
| > 90 days | 12 | 15% |

P25: 15d · Median: 36d · P75: 73d · Max: 231d

Long-hold winners (>90d): SPHR +4.57R 99d, CELC +2.48R 103d, NATR +2.24R 101d, BH +1.76R 123d, SENEA +1.74R 91d.

### Gap Analysis

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| ⚠️ Exit gap-through-stop | 11 (14%) | 55% | +0.11R |
| Normal exits | 69 (86%) | 52% | +0.41R |

Gap exits remain benign — +0.11R avg, 55% win rate. Non-gap expectancy improved to +0.41R (vs +0.38R Run 1). The extra capacity filled with quality signals, not noise.

### 🏆 Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| AEVA | 2025-06-02 | 2025-07-01 | 29 | +5.83R | +$7,857 |
| SPHR | 2025-09-30 | 2026-01-07 | 99 | +4.57R | +$7,402 |
| ARCB | 2026-04-15 | 2026-06-10 | 56 | +3.52R | +$7,808 |
| TERN | 2025-11-25 | 2025-12-18 | 23 | +3.38R | +$5,739 |
| TRS | 2025-07-10 | 2025-09-25 | 77 | +3.31R | +$1,803 |

ARCB (+3.52R) enters the top 5 — a new trade that only entered because the 12% cap had room. Run 1's capacity was full on that day.

### 💀 Bottom 5 Losers

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$7,284 | Gap, small-cap Russell |
| PM | 2025-06-12 | −1.62R | −$1,602 | Gap |
| COF | 2025-12-29 | −1.58R | −$1,253 | Gap |
| MTSI | 2026-01-29 | −1.21R | −$2,479 | Gap |
| JPM | 2025-02-06 | −1.21R | −$1,814 | Normal stop |

NVRI remains the worst loss. COF (−1.58R gap) is new — didn't enter in Run 1. Three of the bottom 5 are gaps, same structural profile as Run 1.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2025-05-05 | 3 | +$2,632 |
| 2026-01-29 | 3 | −$904 |
| 2026-04-15 | 3 | +$5,469 |

One new cluster vs Run 1 (2026-04-15 — strong positive). Longest stop-hit streak: **12 trades**.

### 🔬 Key Findings

1. **Raising the cap from 9% to 12% was a clean win.** +6.5pp return, drawdown virtually unchanged (12.5% vs 12.6%). The additional ~3 concurrent position slots filled with quality setups that were previously being turned away, not with marginal noise trades.

2. **Win rate hit 52.5%.** Every additional trade that entered had a slightly better-than-base win rate — confirming the below_min_position_size rejections were mostly good setups, not garbage signals that happened to be under capacity.

3. **+3R tail grew.** 4 trades in Run 1, 6 here. The extra capacity is materialising as more big winners entering, not as more losses.

4. ⚠️ **Capacity still partially binding.** 56 zero_shares and ~133 below_min_position_size remain — 90 of 281 signals (32%) entered. zero_shares (Russell 2000 names with wide ATR stops) can only be solved by a larger portfolio or per-share cap logic. below_min_position_size rejections will continue until the cap is further loosened or the portfolio grows.

5. **Gap risk profile unchanged.** COF (−1.58R) is new but the structural pattern is the same — exit gaps are now a small positive contributor (+0.11R avg) in the current regime. NVRI (−3.28R) remains the single outlier.

---

## 3️⃣ Run 3 — Stricter Compression · `0ed7de24` · structure_compression_max=0.28

**Change vs Run 2:** `structure_compression_max` 0.35 → 0.28 (stricter terminal squeeze gate; `max_open_risk_pct` kept at 12%)
**Hypothesis:** Requiring a tighter terminal squeeze (28% of the base range vs 35%) filters out lower-quality setups, leaving fewer but higher-conviction entries.

### Results

| Metric | Value | vs Run 2 |
|---|---|---|
| 📈 Return | **+7.74%** ($100,000 to $107,737) | −32.4pp ❌ |
| 📉 Max Drawdown | 15.6% | +3.1pp ❌ |
| 🔢 Trades | 64 closed + 8 open at sim end | −26 |
| 🎯 Win rate | 42.2% (27W / 37L) | −10.3pp ❌ |
| 💚 Avg win | +1.77R (avg +$2,474) | −0.01R |
| 🔴 Avg loss | −1.11R (avg −$1,514) | +0.07R |
| ⚡ Expectancy | **+0.106R** ⚠️ | −0.260R |
| 📊 Profit factor | 1.14 | −0.42 |
| 💰 Gross P&L | wins +$63,770 / losses −$56,033 | — |
| 📡 Signals fired | 162 total — 72 entered, 25 zero_shares, ~63 below_min_position_size, 2 rejected_gap | |
| ⏱️ Avg hold | median 28d (P25: 12d · P75: 65d · Max: 231d) | −8d |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| 🛑 stop_hit | 37 (58%) | −$56,033 | −1.11R |
| 🏃 trail_stop | 27 (42%) | +$63,770 | +1.76R |
| open at end | 8 | — | — |

Stop_hit takes back the lead: 37 vs 27 trail_stop. The exits that ran to profit in Run 2 are now stopping out instead — the filtered setups are not better quality, they're worse.

### R Distribution

```
    <−2.0R :   0  
−2.0 to −1.5R:   2  ##
−1.5 to −1.0R:  35  ###################################
−1.0 to  0.0R:   0  
 0.0 to +1.0R:   6  ######
+1.0 to +2.0R:  14  ##############
+2.0 to +3.0R:   3  ###
       >+3.0R:   4  ####
```

The loss spike at −1.0R to −1.5R is disproportionately large (35 of 64 trades = 55%). The win tail (+3R bucket) held at 4 trades — the big winners still got through — but the right side of the distribution is thin.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 6 | 9% |
| 7–30 days | 27 | 42% |
| 30–90 days | 21 | 33% |
| > 90 days | 10 | 16% |

P25: 12d · Median: 28d · P75: 65d · Max: 231d

Median hold dropped 8 days vs Run 2 — trades are exiting sooner, mostly via stop-hit. The compression filter is selecting setups that roll over quickly.

### Gap Analysis

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| ⚠️ Exit gap-through-stop | 9 (14%) | 44% | −0.03R |
| Normal exits | 55 (86%) | 42% | +0.13R |

Gap exits flipped slightly negative (−0.03R avg vs +0.11R Run 2). More notable: the non-gap win rate is also weaker at 42% — the problem is the setup quality, not gap risk.

### 🏆 Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| SPHR | 2025-09-30 | 2026-01-07 | 99 | +4.57R | +$5,637 |
| ARCB | 2026-04-15 | 2026-06-10 | 56 | +3.52R | +$5,624 |
| TERN | 2025-11-25 | 2025-12-18 | 23 | +3.38R | +$4,648 |
| NEM | 2025-08-13 | 2025-10-17 | 65 | +3.27R | +$4,289 |
| CELC | 2025-10-31 | 2026-02-11 | 103 | +2.48R | +$3,501 |

The same multi-R winners (SPHR, ARCB, TERN) still appear — the compression filter doesn't remove big runners. The problem is the mass of smaller setups that used to be mild winners are now stop-outs.

### 💀 Bottom 5 Losers

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| PM | 2025-06-12 | −1.62R | −$1,457 | Gap |
| COF | 2025-12-29 | −1.58R | −$2,276 | Gap |
| MTSI | 2026-01-29 | −1.21R | −$1,853 | Gap |
| CASH | 2025-05-12 | −1.12R | −$1,441 | Normal stop |
| FIBK | 2025-12-23 | −1.11R | −$1,583 | Normal stop |

NVRI (the −3.28R outlier from Runs 1 and 2) is absent here — it may have been filtered by the tighter compression gate. But the improvement at the extreme tail did not flow through to overall performance.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2026-04-15 | 3 | +$3,935 |

One cluster date (vs 3 in Run 2). Longest stop-hit streak: **10 trades**.

### 🔬 Key Findings

1. ❌ **Hypothesis rejected: tighter squeeze does not mean higher quality.** Win rate fell 10pp (52.5% → 42.2%) and expectancy collapsed by 0.26R. The stricter filter removed setups that were producing wins, not just marginal entries. The 0.35 baseline appears to be the correct calibration for this strategy.

2. **Fewer trades, worse outcomes — not the intended direction.** The compression gate cut signals from ~281 to 162 total (-42%), but per-trade quality got worse. This suggests the 0.28 threshold is cherry-picking exhausted bases, not tightly-coiled ones.

3. **The big runners survived the filter.** SPHR, ARCB, TERN still appear in the top 5 — these setups have very tight terminal structures by nature. But the mid-tier setups (which collectively drove the bulk of Run 2's +40% return) were stripped out.

4. ⚠️ **Stop_hit dominant again.** 37 stop_hits vs 27 trail_stops — a complete reversal from Run 2's 42 trail_stops vs 37 stop_hits. The coin flip is now losing. This is the clearest signal that setup quality degraded.

5. **NVRI outlier absent — minor silver lining.** The −3.28R gap event from prior runs did not appear, suggesting the compression gate does filter some whippy small-cap setups. But this is insufficient to offset the overall quality regression.

6. **Direction for next experiment.** The compression gate should not be tightened further. Explore the other dimensions from the experiments table: `rs_52wk_high_pct` tightening or `vcp_proximity_pct` loosening. Revert `structure_compression_max` to 0.35 before the next run.

---

## 4️⃣ Run 4 — More Capacity · `420b9afa` · max_open_risk_pct=15%

**Change vs Run 2:** `max_open_risk_pct` 12% → 15% (allows up to 10 concurrent positions vs 8; `structure_compression_max` reverted to 0.35)
**Hypothesis:** 12% was still leaving some valid signals on the table — loosening to 15% squeezes out more return with acceptable drawdown.

### Results

| Metric | Value | vs Run 2 |
|---|---|---|
| 📈 Return | **+14.16%** ($100,000 to $114,162) | −26.0pp ❌ |
| 📉 Max Drawdown | 22.0% | +9.5pp ❌ |
| 🔢 Trades | 106 closed + 10 open at sim end | +26 |
| 🎯 Win rate | 43.4% (46W / 60L) | −9.1pp ❌ |
| 💚 Avg win | +1.74R (avg +$2,561) | −0.02R |
| 🔴 Avg loss | −1.12R (avg −$1,716) | +0.05R |
| ⚡ Expectancy | **+0.123R** ⚠️ | −0.243R |
| 📊 Profit factor | 1.14 | −0.42 |
| 💰 Gross P&L | wins +$117,239 / losses −$103,076 | — |
| 📡 Signals fired | 306 total — 116 entered, 51 zero_shares, ~136 below_min_position_size, 3 rejected_gap | |
| ⏱️ Avg hold | median 29d (P25: 13d · P75: 65d · Max: 231d) | −7d |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| 🛑 stop_hit | 58 (55%) | −$101,859 | −1.14R |
| 🏃 trail_stop | 47 (44%) | +$117,238 | +1.71R |
| ⏳ time_exit | 1 (<1%) | −$1,216 | −0.84R |
| open at end | 10 | — | — |

Stop_hit is now clearly dominant — 58 vs 47 trail_stop. More than half the trades are stopping out. The extra slots are filling with setups that fail, not setups that run.

### R Distribution

```
    <−2.0R :   1  #
−2.0 to −1.5R:   2  ##
−1.5 to −1.0R:  55  #######################################################
−1.0 to  0.0R:   2  ##
 0.0 to +1.0R:  13  #############
+1.0 to +2.0R:  21  #####################
+2.0 to +3.0R:   6  ######
       >+3.0R:   6  ######
```

The loss spike at −1.5R to −1.0R is enormous (55 trades = 52% of all closed). The win tail held (+3R bucket still 6 trades) but is dwarfed by the loss mass. Gross losses ($103k) nearly equal gross wins ($117k) despite 116 trades.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 12 | 11% |
| 7–30 days | 43 | 41% |
| 30–90 days | 38 | 36% |
| > 90 days | 13 | 12% |

P25: 13d · Median: 29d · P75: 65d · Max: 231d

### Gap Analysis

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| ⚠️ Exit gap-through-stop | 14 (13%) | 50% | +0.06R |
| Normal exits | 92 (87%) | 42% | +0.13R |

Gap exits are neutral (+0.06R). The problem is the 42% win rate on normal exits — down from 52% in Run 2. The extra slots are not adding noise via gaps; they're adding setups that simply fail on the merits.

### 🏆 Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| AEVA | 2025-06-02 | 2025-07-01 | 29 | +5.83R | +$7,576 |
| SPHR | 2025-09-30 | 2026-01-07 | 99 | +4.57R | +$5,084 |
| ARCB | 2026-04-15 | 2026-06-10 | 56 | +3.52R | +$6,925 |
| TERN | 2025-11-25 | 2025-12-18 | 23 | +3.38R | +$5,421 |
| TRS | 2025-07-10 | 2025-09-25 | 77 | +3.31R | +$4,942 |

Same top-5 names as Run 2 — confirming the best setups entered regardless of the cap level. AEVA (+5.83R) reappears as it also cleared the 0.35 compression threshold.

### 💀 Bottom 5 Losers

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$6,468 | Gap, small-cap Russell |
| PM | 2025-06-12 | −1.62R | −$1,576 | Gap |
| COF | 2025-12-29 | −1.58R | −$1,858 | Gap |
| MTSI | 2026-01-29 | −1.21R | −$2,214 | Gap |
| JPM | 2025-02-06 | −1.21R | −$1,814 | Normal stop |

NVRI (−3.28R) is back — the 0.35 compression threshold re-admitted it. Same gap-driven worst-loss profile as Run 2.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2025-05-05 | 3 | +$2,536 |
| 2026-01-29 | 4 | −$2,731 |
| 2026-02-23 | 3 | −$6,611 |
| 2026-04-09 | 3 | −$6,479 |
| 2026-04-15 | 3 | +$4,849 |

**5 cluster dates vs 3 in Run 2.** Three of the five are severe losses: 2026-02-23 (−$6,611) and 2026-04-09 (−$6,479) together account for −$13k in a short window — a significant chunk of the overall underperformance. Longest stop-hit streak: **15 trades**.

### 🔬 Key Findings

1. ❌ **12% is the ceiling, not a waypoint.** Raising to 15% did not unlock better setups — it unlocked correlated losers. Win rate fell from 52.5% to 43.4% and drawdown nearly doubled (22% vs 12.5%). The 12% cap appears to be a natural quality filter, not just an exposure limit.

2. **Cluster losses drove the drawdown.** Three cluster days in Feb–Apr 2026 (2026-01-29, 2026-02-23, 2026-04-09) produced −$15k combined. At 12%, those same days had fewer concurrent positions and less concentrated P&L impact. The extra slots amplified correlated exposure at exactly the wrong moments.

3. **Stop-hit streak reached 15.** The longest consecutive run of losses in Run 2 was 12 — here it reached 15. A real portfolio would be psychologically tested well before the edge reasserted itself.

4. **Gross losses nearly matched gross wins.** $117k wins vs $103k losses on 106 trades. That's a profit factor of 1.14 — almost coin-flip territory despite a technically positive edge. Any slight regime shift or slippage increase would push it negative.

5. **The best setups are indifferent to capacity level.** The same top-5 names (AEVA, SPHR, ARCB, TERN, TRS) appear across Runs 2 and 4 — the big winners enter regardless of cap setting. What changes is the quality of the marginal setups that fill the remaining slots.

6. **Direction confirmed: stay at 12%, explore other axes.** The capacity dimension has been fully explored (9% too tight, 15% too loose, 12% optimal). Next experiments should focus on entry quality filters — `rs_52wk_high_pct` tightening (3%) or `vcp_proximity_pct` loosening (7%) — rather than adjusting capacity further.

---

## 5️⃣ Run 5 — Tighter RS Gate · `dfb4e7b3` · rs_52wk_high_pct=3%

**Change vs Run 2:** `rs_52wk_high_pct` 5% → 3% (RS line must be within 3% of its own 52-week high, not 5%)
**Hypothesis:** Requiring the RS line to be closer to its own 52-week high filters out laggards and leaves only confirmed market leaders.

### Results

| Metric | Value | vs Run 2 |
|---|---|---|
| 📈 Return | **+20.45%** ($100,000 to $120,452) | −19.7pp ❌ |
| 📉 Max Drawdown | 13.3% | +0.8pp |
| 🔢 Trades | 85 closed + 10 open at sim end | −5 |
| 🎯 Win rate | 44.7% (38W / 47L) | −7.8pp ❌ |
| 💚 Avg win | +1.98R (avg +$2,983) | +0.22R ✅ |
| 🔴 Avg loss | −1.10R (avg −$1,750) | +0.07R ✅ |
| ⚡ Expectancy | **+0.281R** ⚠️ | −0.085R |
| 📊 Profit factor | 1.25 | −0.31 |
| 💰 Gross P&L | wins +$102,612 / losses −$82,160 | — |
| 📡 Signals fired | 240 total — 95 entered, 31 zero_shares, ~111 below_min_position_size, 3 rejected_gap | |
| ⏱️ Avg hold | median 28d (P25: 13d · P75: 65d · Max: 231d) | −8d |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| 🛑 stop_hit | 46 (54%) | −$80,854 | −1.10R |
| 🏃 trail_stop | 38 (45%) | +$102,612 | +1.98R |
| ⏳ time_exit | 1 (<1%) | −$1,306 | −0.84R |
| open at end | 10 | — | — |

Stop_hit leads again (54% vs 46% in Run 2). The stricter RS gate is removing winners from the portfolio and replacing them with stop-outs.

### R Distribution

```
    <−2.0R :   0  
−2.0 to −1.5R:   1  #
−1.5 to −1.0R:  45  #############################################
−1.0 to  0.0R:   1  #
 0.0 to +1.0R:   8  ########
+1.0 to +2.0R:  19  ###################
+2.0 to +3.0R:   5  #####
       >+3.0R:   6  ######
```

The loss spike at −1.5R to −1.0R is extreme (45 of 85 trades = 53%). The win tail (+3R) held at 6 trades — but the middle of the distribution is dominated by stop-outs. Individual winners are larger (+1.98R avg) but there simply aren't enough of them.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 12 | 14% |
| 7–30 days | 34 | 40% |
| 30–90 days | 27 | 32% |
| > 90 days | 12 | 14% |

P25: 13d · Median: 28d · P75: 65d · Max: 231d

### Gap Analysis

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| ⚠️ Exit gap-through-stop | 10 (12%) | 60% | +0.30R |
| Normal exits | 75 (88%) | 43% | +0.28R |

An unusual result: gap exits were actually *positive* this run (+0.30R, 60% WR) — the RS filter may have inadvertently screened out some of the gappy names. But the 43% non-gap win rate tells the real story.

### 🏆 Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| TERN | 2025-11-13 | 2025-12-18 | 35 | +7.85R | +$8,227 |
| AEVA | 2025-06-02 | 2025-07-01 | 29 | +5.83R | +$7,857 |
| SPHR | 2025-09-30 | 2026-01-07 | 99 | +4.57R | +$7,244 |
| MRVL | 2026-05-07 | 2026-06-05 | 29 | +4.42R | +$6,567 |
| TER | 2025-12-11 | 2026-03-03 | 82 | +4.07R | +$5,470 |

TERN jumps to +7.85R (vs +3.38R in Run 2) — it entered 12 days earlier in this run. MRVL (+4.42R) and TER (+4.07R) are new additions. The win tail is genuinely strong.

### 💀 Bottom 5 Losers

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| JCI | 2026-01-05 | −1.92R | −$2,848 | Gap |
| MTSI | 2026-01-29 | −1.21R | −$2,190 | Gap |
| JPM | 2025-02-06 | −1.21R | −$1,814 | Normal stop |
| RTX | 2025-11-12 | −1.18R | −$1,883 | Normal stop |
| SMBK | 2025-02-10 | −1.13R | −$1,694 | Normal stop |

NVRI (−3.28R) is absent — the RS 3% filter screened it out. Only 2 gap events in the bottom 5 (vs 3 in Run 2). The tail risk improved at the extreme end, but not enough to matter.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2025-05-06 | 3 | +$5,557 |
| 2025-11-06 | 4 | −$4,574 |
| 2025-12-11 | 3 | +$12,066 |
| 2026-01-29 | 3 | −$6,087 |

The 2025-12-11 cluster (+$12,066) is the best single-day cluster across all runs. Longest stop-hit streak: **13 trades**.

### 🔬 What the RS Filter Actually Removed

31 trades that executed in Run 2 were blocked by the 3% RS gate in Run 5. We know their outcomes from Run 2's records:

| Segment | Trades | Win% | Avg R | P&L (as recorded in Run 2) |
|---|---|---|---|---|
| Removed by tighter RS | 31 | **58.1%** | **+0.465R** | **+$27,665** |
| Kept by Run 5 (shared trades) | 49 | 49.0% | +0.251R | ~$12,335 |

The filter discarded the better half and kept the worse half. The removed trades included TERN (+3.38R), ARCB (+3.52R), TRS (+3.31R), CFG (+2.41R), HSHP (+2.36R). It also removed NVRI (−3.28R) and a handful of gap losers — but the net of those 31 was strongly positive.

Note: Run 5's $20k return is not simply "Run 2 minus $27k." When the RS gate blocked those 31 signals, capacity freed up for 36 different signals to enter instead. Run 5's total is the shared 49 trades (~$12k) plus those 36 replacements (~$8k).

### 🔬 Key Findings

1. ❌ **Hypothesis inverted: the RS filter removed emerging leaders, not laggards.** The 31 trades screened out by the 3% threshold had a 58.1% win rate (vs 49.0% for the trades it kept, and vs 44.7% for Run 5 overall). The RS filter was cutting the strategy's best setups and keeping the weaker ones.

2. **Why this happens: 3% means the RS line has already peaked.** A stock with RS within 3% of its 52-week high is already a confirmed, well-known leader. The best VCP setups are stocks *building toward* RS leadership, not ones already there. The 5% threshold captures that emerging phase; 3% misses it entirely.

3. **Individual trade quality improved, but frequency of winning collapsed.** Avg win R rose to +1.98R (from +1.76R) and avg loss tightened to −1.10R (from −1.17R). The remaining trades are genuinely higher quality one-by-one — but there aren't enough of them winning to sustain overall performance.

4. **The tail risk improvement is real but insufficient.** NVRI (−3.28R) was filtered out. The bottom 5 losses are less severe. But saving $7k in tail risk while losing $27k in filtered winners is a poor exchange.

5. **5% is the correct RS threshold.** The 5% window captures stocks in the process of establishing leadership — the most fertile ground for VCP pre-breakout entries. Do not tighten further.

---

## 6️⃣ Run 6 — Looser Proximity · `c55ed442` · vcp_proximity_pct=7%

**Change vs Run 2:** `vcp_proximity_pct` 5% → 7% (entry allowed up to 7% below the 50-day pivot, not 5%)
**Hypothesis:** Stocks at 6–7% below the pivot are still valid pre-breakout setups; loosening slightly should add more tradeable signals without sacrificing quality.

### Results

| Metric | Value | vs Run 2 |
|---|---|---|
| 📈 Return | **+10.35%** ($100,000 to $110,352) | −29.8pp ❌ |
| 📉 Max Drawdown | 17.7% | +5.2pp ❌ |
| 🔢 Trades | 91 closed + 9 open at sim end | +11 |
| 🎯 Win rate | 45.1% (41W / 50L) | −7.4pp ❌ |
| 💚 Avg win | +1.63R (avg +$2,297) | −0.13R ❌ |
| 🔴 Avg loss | −1.14R (avg −$1,677) | +0.03R |
| ⚡ Expectancy | **+0.109R** ⚠️ | −0.257R |
| 📊 Profit factor | 1.12 | −0.44 |
| 💰 Gross P&L | wins +$94,186 / losses −$83,833 | — |
| 📡 Signals fired | 348 total — 100 entered, 64 zero_shares, ~180 below_min_position_size, 4 rejected_gap | |
| ⏱️ Avg hold | median 29d (P25: 13d · P75: 65d · Max: 231d) | −7d |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| 🛑 stop_hit | 49 (54%) | −$82,563 | −1.15R |
| 🏃 trail_stop | 41 (45%) | +$94,186 | +1.63R |
| ⏳ time_exit | 1 (<1%) | −$1,270 | −0.84R |
| open at end | 9 | — | — |

Stop_hit dominant again (54% vs 46% in Run 2). Unlike the RS run where individual winners got bigger, here both the win rate AND avg win R dropped — the new setups are weaker on every dimension.

### R Distribution

```
    <−2.0R :   1  #
−2.0 to −1.5R:   1  #
−1.5 to −1.0R:  47  ###############################################
−1.0 to  0.0R:   1  #
 0.0 to +1.0R:  11  ###########
+1.0 to +2.0R:  21  #####################
+2.0 to +3.0R:   5  #####
       >+3.0R:   4  ####
```

The familiar loss spike (47 of 91 = 52% in the −1.5R to −1.0R band). The +3R tail shrunk to 4 trades vs 6 in Run 2 — big runners are fewer here.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 8 | 9% |
| 7–30 days | 38 | 42% |
| 30–90 days | 33 | 36% |
| > 90 days | 12 | 13% |

P25: 13d · Median: 29d · P75: 65d · Max: 231d

### Gap Analysis

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| ⚠️ Exit gap-through-stop | 13 (14%) | 54% | +0.18R |
| Normal exits | 78 (86%) | 44% | +0.10R |

Non-gap win rate slipped to 44%. The problem is signal quality, not gap exposure.

### 🏆 Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| AEVA | 2025-06-02 | 2025-07-01 | 29 | +5.83R | +$7,730 |
| TERN | 2025-11-25 | 2025-12-18 | 23 | +3.38R | +$5,614 |
| TRS | 2025-07-11 | 2025-09-25 | 76 | +3.29R | +$5,031 |
| NEM | 2025-08-13 | 2025-10-17 | 65 | +3.27R | +$1,716 |
| CELC | 2025-10-31 | 2026-02-11 | 103 | +2.48R | +$4,206 |

SPHR (consistently +4.57R in prior runs) drops out of the top 5. The best multi-R names are still showing up but the field is thinner.

### 💀 Bottom 5 Losers

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$6,586 | Gap |
| PM | 2025-06-12 | −1.62R | −$1,563 | Gap |
| MTSI | 2026-01-29 | −1.21R | −$2,214 | Gap |
| JPM | 2025-02-06 | −1.21R | −$1,814 | Normal stop |
| ATLO | 2025-11-17 | −1.21R | −$1,033 | Normal stop |

NVRI re-appears (proximity filter didn't remove it). Gap exposure back at the top. Same profile as Run 2 at the tail — the proximity change doesn't affect the worst-loss dynamics.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2025-05-05 | 3 | +$2,584 |
| 2026-01-29 | 4 | −$1,707 |
| 2026-02-23 | 3 | −$5,782 |
| 2026-04-09 | 3 | −$6,599 |

Four cluster dates, three of them losses. The Feb–Apr 2026 cluster pair (−$12k combined) echoes Run 4's pattern. More signals = more concurrent positions on volatile days. Longest stop-hit streak: **15 trades**.

### 🔬 What the Proximity Change Added and Displaced

| Segment | Trades | Win% | Avg R | P&L |
|---|---|---|---|---|
| Shared with Run 2 | 59 | 54.2% | +0.373R | +$29,390 |
| Added by 7% threshold (new) | 32 | **28.1%** | **−0.376R** | **−$19,037** |
| Displaced from Run 2 (capacity) | 21 | 47.6% | +0.348R | +$11,919 |

The 32 trades only possible at 7% proximity had a **28.1% win rate** — nearly 3 of every 4 stopped out. They're almost entirely stocks that were 5–7% below the pivot: too far away to break out cleanly, still needing to consolidate further. The accounting checks out: Run 6 P&L = shared $29k − added losses $19k ≈ $10k ✓.

### 🔬 Key Findings

1. ❌ **Stocks at 6–7% below pivot are not ready.** The 32 unique-to-7% trades won just 28.1% of the time. A stock that far from the pivot is still building its base — it's a valid *watchlist* candidate but a premature entry. The 5% threshold correctly identifies stocks close enough to the pivot that the breakout is imminent.

2. **More signals, worse quality — a consistent pattern.** Every experiment that increased the signal count (looser proximity, higher cap) degraded win rate into the 43–45% range. Every experiment that reduced it (tighter compression, tighter RS) also degraded win rate. Run 2's signal pool appears to be at a natural quality optimum.

3. **Avg win R also declined.** Unlike the RS run (where winners got bigger even as win rate fell), here both win rate (−7.4pp) and avg win R (−0.13R) dropped. The 6–7% proximity zone isn't just adding failures — it's displacing setups that would have produced larger wins.

4. **Cluster losses intensified.** The Feb–Apr 2026 cluster dates produced −$12k combined, mirroring Run 4 at 15% cap. More open positions during stress events compounds the drawdown regardless of how the extra capacity was filled.

5. **5% is the correct proximity threshold.** Being within 5% of the 50-day pivot identifies stocks at the final stage of base construction, where the breakout attempt is both likely and close in time. Loosening to 7% pulls in stocks still mid-base. The gate is working correctly at 5% — do not loosen it.

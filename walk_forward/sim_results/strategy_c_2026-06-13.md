# Strategy C — VCP Pre-Breakout · Session 2026-06-13

**Universe:** Nasdaq-100 + S&P 500 + Russell 2000 — 2,133 eligible tickers (after min_ticker_days=700 filter)
**Sim period:** 2021-10-01 to 2026-06-12 · **1,179 trading days (~4.7 years)**

**Fixed across all runs in this session:**
- EMA chain guard moved from shared engine into each strategy's `evaluate()`
- Conviction decoupled from `near_52wk_high` — now only A+B co-fire triggers `elevated`; Strategy C is always `standard`
- Russell 2000 added (universe expanded from ~515 to 2,133 tickers)

---

## Overview

| # | run_id | Change vs base | Return | Max DD | Trades | Win% | Expectancy | PF |
|---|--------|----------------|--------|--------|--------|------|------------|----|
| 1 | `967091fa` | **Base** | **+39.75%** | 24.7% | 187 | 44.4% | +0.207R | 1.30 |
| 2 | `5040acb1` | vcp_proximity 5%→3% | +21.58% | 23.8% | 180 | 45.0% | +0.133R | 1.17 |
| 3 | `4f434ff4` | max_pos_risk 1.25%→1.5%, max_open_risk 10%→9% | +19.89% | 27.3% | 153 | 43.5% | +0.106R | 1.16 |

**Run 1 (base) remains the best configuration.** Both tweaks tested so far have hurt.

- **Run 2 (tighter proximity):** Filtered out valid pre-breakout setups. The stocks at 3–5% from pivot go on to produce the strongest moves. AEVA (+5.83R) was the casualty.
- **Run 3 (larger size + tighter cap):** The combination of 1.5% per-trade risk and 9% aggregate cap squeezes max concurrent positions from ~8 to ~6, rejecting 34 more trades and reducing total return by ~20pp. Larger position size amplifies dollar P&L per winner but not enough to compensate for the lost trade count.

---

## Run 1 — Base · `967091fa` · vcp_proximity_pct=5%

### Parameters

| Group | Param | Value |
|---|---|---|
| **Risk** | `max_position_risk_pct` | 1.25% |
| | `max_open_risk_pct` | 10.0% |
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
| **C-specific** | `vcp_proximity_pct` | **5%** |
| **Trail** | `trail_trigger_r` | 1.5R |
| | ATR buckets | low 1.5x, mid 2.0x, high 2.5x |

### Results

| Metric | Value |
|---|---|
| **Return** | **+39.75%** ($100,000 to $139,750) |
| **Max Drawdown** | 24.7% |
| **Trades** | 187 closed + 11 open at sim end |
| **Win rate** | 44.4% (83W / 104L) |
| **Avg win** | +1.77R (avg +$2,086) |
| **Avg loss** | −1.04R (avg −$1,282) |
| **Expectancy** | **+0.207R** |
| **Profit factor** | 1.30 |
| **Gross P&L** | wins +$173,097 / losses −$133,347 |
| **Signals fired** | 575 total — 187 entered, 78 zero_shares, ~303 below_min_position_size, 7 rejected_gap |
| **Avg hold** | 53.7 cal days (median 39d) |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| trail_stop | 84 (47%) | +$172,972 | +1.75R |
| stop_hit | 93 (52%) | −$132,130 | −1.15R |
| time_exit | 1 (<1%) | −$1,091 | −0.84R |
| open at end | 11 | — | — |

### R Distribution

```
    <−2.0R :   2  ##
−2.0 to −1.5R:   3  ###
−1.5 to −1.0R:  88  ████████████████████████████████████████  (core loss band)
−1.0 to  0.0R:   2  ##
 0.0 to +1.0R:  17  #################
+1.0 to +2.0R:  41  #########################################
+2.0 to +3.0R:  15  ###############
       >+3.0R:  10  ##########
```

The loss distribution is extremely tight — 88 of 95 losses fall in the −1.0R to −1.5R band. The two outliers below −2R are both exit gap events.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 11 | 6% |
| 7–30 days | 59 | 33% |
| 30–90 days | 75 | 42% |
| > 90 days | 33 | 19% |

P25: 16d · Median: 39d · P75: 77d · Max: 260d (TTWO)

The long tail contains some of the best winners: WELL +3.06R held 202d, IP +2.01R held 162d, GRMN +1.78R held 194d.

### Gap Analysis

Entry fills always occur at `signal_close × 1.005`. If `bar.low > limit_price` on entry day, the signal is `rejected_gap` (7 occurrences). Entry gaps do not affect stop geometry.

The `gap_filled` flag is set on **exits**: when a bar opens at or below the stop price, the position fills at `bar.open`, causing a larger-than-1R loss.

| Segment | Trades | WR | Avg R | Total P&L |
|---|---|---|---|---|
| Exit gap-through-stop | 25 (14%) | 40% | −0.21R | −$7,060 |
| Normal exits | 153 (86%) | 48% | +0.29R | +$46,810 |

**7 of the 10 worst losses are exit gap events.**

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$5,983 | Small-cap Russell; gapped through stop |
| WDAY | 2023-09-11 | −2.01R | −$1,969 | Enterprise SaaS earnings gap |
| DRI | 2022-11-28 | −1.95R | −$2,194 | Sector reversal |
| PM | 2025-06-12 | −1.62R | −$1,298 | — |
| CRM | 2021-10-27 | −1.56R | −$1,935 | Large-cap gap |
| ZBH | 2023-06-26 | −1.39R | −$1,380 | — |
| MTSI | 2026-01-29 | −1.21R | −$2,046 | — |

### Entry Clustering

| Date | Entries | Closed P&L | Verdict |
|---|---|---|---|
| 2021-12-30 | 4 | −$5,076 | Year-end reversal |
| 2023-04-17 | 3 | −$3,410 | Sector weakness |
| 2023-09-11 | 3 | −$4,151 | Includes WDAY gap |
| 2022-11-28 | 3 | −$977 | Mixed |
| 2023-11-22 | 3 | +$4,730 | Strong period |
| 2024-08-16 | 3 | +$2,438 | Good entry point |
| 2025-05-05 | 3 | +$2,258 | Regime breakout |
| 2026-04-15 | 3 | +$4,491 | Strong finish |

Longest consecutive stop-hit streak: **12 trades**

### Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| AEVA | 2025-06-02 | 2025-07-01 | 29 | +5.83R | +$6,771 |
| SPHR | 2025-09-30 | 2026-01-07 | 99 | +4.57R | +$5,137 |
| TRGP | 2024-10-23 | 2024-12-02 | 40 | +4.10R | +$4,855 |
| MPC | 2022-04-08 | 2022-06-10 | 63 | +4.04R | +$4,681 |
| ARCB | 2026-04-15 | 2026-06-10 | 56 | +3.52R | +$6,414 |

### Bottom 5 Losers

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$5,983 | Gap, small-cap |
| WDAY | 2023-09-11 | −2.01R | −$1,969 | Gap, earnings |
| DRI | 2022-11-28 | −1.95R | −$2,194 | Gap |
| PM | 2025-06-12 | −1.62R | −$1,298 | Gap |
| CRM | 2021-10-27 | −1.56R | −$1,935 | Gap |

### Key Findings

1. **Expanded universe unlocked the edge.** The same strategy on 515 tickers produced +0.037R expectancy. On 2,133 it produces +0.207R — the VCP gates are selective enough that more tickers only adds top-quality setups.

2. **Loss control is excellent.** The −1.0R to −1.5R loss band is clean and consistent. Virtually all losses are bounded; the ATR trail is performing as designed.

3. **Gaps are the primary risk.** 7 of 10 worst losses are exit gap events. Non-gap expectancy (+0.29R) is materially better than gap expectancy (−0.21R).

4. **Trail lets winners run.** 33 trades held >90 days including 10 trades >+3R. The 1.5R trigger and volatility-bucketed multipliers are working.

5. **Capacity is partly binding.** 303 of 575 signals rejected by `below_min_position_size` and 78 by `zero_shares`. Only 187 of 575 (32%) entered. Increasing portfolio size or loosening `min_position_risk_pct` could unlock more trades.

6. **Clustering is manageable.** Worst cluster events align with market corrections — a stricter regime filter might partially avoid these.

---

## Run 2 — Tighter Proximity · `5040acb1` · vcp_proximity_pct=3%

**Change vs Run 1:** `vcp_proximity_pct` 5% → 3%
**Hypothesis:** Only the very tightest pre-breakout setups; better stop geometry.

### Results

| Metric | Value | vs Run 1 |
|---|---|---|
| **Return** | **+21.58%** ($100,000 to $121,582) | −18.2pp |
| **Max Drawdown** | 23.8% | −0.9pp |
| **Trades** | 171 closed + 9 open at sim end | −16 |
| **Win rate** | 45.0% (77W / 94L) | +0.6pp |
| **Avg win** | +1.70R | −0.07R |
| **Avg loss** | −1.15R | −0.11R (wider) |
| **Expectancy** | **+0.133R** | −0.074R |
| **Profit factor** | 1.17 | −0.13 |
| **Gross P&L** | wins +$149,942 / losses −$128,360 | — |
| **Signals fired** | 509 total — 180 entered, 130 zero_shares, ~191 below_min_position_size, 8 rejected_gap | |
| **Avg hold** | median 38d | −1d |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| trail_stop | 78 (46%) | +$149,814 | +1.67R |
| stop_hit | 92 (54%) | −$127,463 | −1.16R |
| time_exit | 1 (<1%) | −$769 | −0.84R |
| open at end | 9 | — | — |

### R Distribution

```
    <−2.0R :   2  ##
−2.0 to −1.5R:   3  ###
−1.5 to −1.0R:  87  #######################################################################################
−1.0 to  0.0R:   2  ##
 0.0 to +1.0R:  16  ################
+1.0 to +2.0R:  41  #########################################
+2.0 to +3.0R:  10  ##########
       >+3.0R:  10  ##########
```

Shape is nearly identical to Run 1. The big-winner count (>+3R) is the same at 10, but the +2R to +3R band contracted from 15 to 10 trades — the mid-range runners were removed by the proximity filter.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 11 | 6% |
| 7–30 days | 52 | 30% |
| 30–90 days | 80 | 47% |
| > 90 days | 28 | 16% |

P25: 16d · Median: 38d · P75: 77d · Max: 260d

Long-hold winners (>90d, best by R): PWR +3.34R 104d, WELL +3.06R 202d, ULTA +2.25R 93d, PH +2.09R 176d, IP +2.01R 162d.

### Gap Analysis

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| Exit gap-through-stop | 23 (13%) | 30% | −0.59R |
| Normal exits | 148 (87%) | 47% | +0.25R |

Gap avg R worsened significantly (−0.21R → −0.59R) despite similar count (25 → 23). The non-gap avg R also slipped (+0.29R → +0.25R). Tighter proximity did not reduce gap risk and slightly degraded normal-exit quality.

### Worst Losses

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$5,185 | Gap, small-cap |
| WDAY | 2023-09-11 | −2.01R | −$2,068 | Gap, earnings |
| DRI | 2022-11-28 | −1.95R | −$2,225 | Gap |
| PM | 2025-06-12 | −1.62R | −$2,066 | Gap |
| CRM | 2021-10-27 | −1.56R | −$1,935 | Gap |

Top 5 losers are identical tickers to Run 1 — same positions, similar sizing. The proximity filter did not avoid the problem positions.

### Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| TRGP | 2024-10-23 | 2024-12-02 | 40 | +4.10R | +$4,823 |
| TER | 2025-12-11 | 2026-03-03 | 82 | +4.07R | +$5,271 |
| MPC | 2022-04-08 | 2022-06-10 | 63 | +4.04R | +$4,760 |
| ARCB | 2026-04-15 | 2026-06-10 | 56 | +3.52R | +$5,299 |
| TERN | 2025-11-25 | 2025-12-18 | 23 | +3.38R | +$4,512 |

AEVA (+5.83R, the top winner in Run 1) does not appear — it was filtered out by the tighter proximity requirement.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2021-12-30 | 4 | −$5,076 |
| 2022-11-28 | 3 | −$1,023 |
| 2023-04-17 | 3 | −$3,456 |
| 2023-11-22 | 4 | +$6,089 |
| 2024-05-10 | 3 | −$524 |
| 2024-08-16 | 3 | +$2,518 |
| 2024-12-03 | 3 | +$3,035 |
| 2025-05-06 | 4 | +$6,926 |
| 2025-11-06 | 3 | −$4,515 |
| 2026-01-29 | 3 | −$643 |

More cluster dates (10 vs 8) despite fewer total trades — the tighter filter concentrates entries on the same regime-driven days rather than spreading them. Longest stop-hit streak: **11 trades**.

### Key Findings

1. **Tighter proximity backfired.** Reducing from 5% to 3% cut the best winners while keeping most of the losers. AEVA (+5.83R) was filtered; the same gap-loss tickers (NVRI, WDAY, DRI) remained. The proximity gate screens quality, not risk.

2. **Signal composition shifted.** Zero_shares count nearly doubled (78 → 130) even though total signals fell (575 → 509). The 3% band appears to favour tighter Russell 2000 names that have very wide ATR stops, making them unfillable under the per-trade risk budget.

3. **+2R to +3R band thinned.** Run 1 had 15 trades in this range; Run 2 has 10. The mid-range compounders — the trades that generate consistent P&L between the big winners — were filtered disproportionately.

4. **Gap risk unchanged.** Proximity filter had no effect on exit gap losses. The problem is overnight holding risk (earnings, macro), not entry-side selection.

5. **Base run (5%) is the better configuration.** Return is +18pp higher with better expectancy (+0.207R vs +0.133R) and no meaningful drawdown difference.

---

## Suggested Next Experiments

| # | Change | Hypothesis | Expected effect | Status |
|---|---|---|---|---|
| 1 | `vcp_proximity_pct`: 5% → 3% | Tighter pre-breakout only | Fewer trades, better R:R | **Tested (Run 2) — reverted. Backfired.** |
| 2 | `max_position_risk_pct` 1.25→1.5%, `max_open_risk_pct` 10→9% | Larger size, slightly tighter cap | Higher dollar returns | **Tested (Run 3) — reverted. Reduced capacity, hurt returns.** |
| 3 | `structure_compression_max`: 0.35 → 0.28 | Stricter terminal squeeze | Fewer but higher-quality trades | Pending |
| 4 | `rs_52wk_high_pct`: 5% → 3% | RS must be very near its own high | Stricter leadership screen | Pending |
| 5 | Exit-gap sizing: halve shares on high-IV or earnings-proximity names | Reduce worst-loss exposure | Avg loss tighter, small hit to wins | Pending |
| 6 | Limit entries per day to 2 | Reduce correlated cluster exposure | Lower max drawdown | Pending |

---

## Run 3 — Larger Position Size · `4f434ff4` · max_position_risk_pct=1.5%, max_open_risk_pct=9.0%

**Changes vs Run 1:**
- `max_position_risk_pct`: 1.25% → 1.5% (larger per-trade risk)
- `max_open_risk_pct`: 10.0% → 9.0% (tighter aggregate cap)
- All other params identical to Run 1 (vcp_proximity_pct=5%)

**Hypothesis:** Larger position sizing would amplify dollar returns on the same quality setups.

### Results

| Metric | Value | vs Run 1 |
|---|---|---|
| **Return** | **+19.89%** ($100,000 to $119,887) | −19.9pp |
| **Max Drawdown** | 27.3% | +2.6pp (worse) |
| **Trades** | 147 closed + 6 open at sim end | −40 |
| **Win rate** | 43.5% (64W / 83L) | −0.9pp |
| **Avg win** | +1.72R | −0.05R |
| **Avg loss** | −1.14R | −0.10R (wider) |
| **Expectancy** | **+0.106R** | −0.101R |
| **Profit factor** | 1.16 | −0.14 |
| **Gross P&L** | wins +$147,759 / losses −$127,872 | — |
| **Signals fired** | 592 total — 153 entered, 111 zero_shares, ~322 below_min_position_size, 6 rejected_gap | |
| **Avg hold** | median 39d | flat |

### Exit Breakdown

| Reason | Trades | P&L | Avg R |
|---|---|---|---|
| trail_stop | 65 (44%) | +$147,613 | +1.70R |
| stop_hit | 81 (55%) | −$126,617 | −1.16R |
| time_exit | 1 (<1%) | −$1,109 | −0.84R |
| open at end | 6 | — | — |

### R Distribution

```
    <−2.0R :   2  ##
−2.0 to −1.5R:   2  ##
−1.5 to −1.0R:  77  #############################################################################
−1.0 to  0.0R:   2  ##
 0.0 to +1.0R:  13  #############
+1.0 to +2.0R:  34  ##################################
+2.0 to +3.0R:  11  ###########
       >+3.0R:   6  ######
```

The +3R tail contracted sharply: 10 trades in Run 1, only 6 here. The missing trades are not different positions — they are positions that were never entered because the aggregate cap was hit earlier.

### Hold Time Distribution

| Bucket | Count | % |
|---|---|---|
| < 7 days | 11 | 7% |
| 7–30 days | 47 | 32% |
| 30–90 days | 65 | 44% |
| > 90 days | 24 | 16% |

P25: 17d · Median: 39d · P75: 76d · Max: 260d

Long-hold winners (>90d, best by R): SPHR +4.57R 99d, CASY +2.84R 118d, CELC +2.48R 103d, ULTA +2.25R 93d.

### Gap Analysis

| Segment | Trades | WR | Avg R |
|---|---|---|---|
| Exit gap-through-stop | 21 (14%) | 33% | −0.44R |
| Normal exits | 126 (86%) | 45% | +0.20R |

Gap avg R worsened (−0.21R → −0.44R) and non-gap avg R also declined (+0.29R → +0.20R). Larger position size amplifies both winners and losers in dollar terms, but the R-based deterioration signals fewer good trades were entered overall.

### Top 5 Winners

| Ticker | Entry | Exit | Days | R | $ |
|---|---|---|---|---|---|
| AEVA | 2025-06-02 | 2025-07-01 | 29 | +5.83R | +$7,436 |
| SPHR | 2025-09-30 | 2026-01-07 | 99 | +4.57R | +$5,637 |
| TRGP | 2024-10-23 | 2024-12-02 | 40 | +4.10R | +$5,235 |
| MPC | 2022-04-08 | 2022-06-10 | 63 | +4.04R | +$5,945 |
| TERN | 2025-11-25 | 2025-12-18 | 23 | +3.38R | +$5,364 |

Same top-4 tickers as Run 1 with larger dollar amounts — confirming the sizing increase works on winners. The problem is capacity: not enough of them get in.

### Worst Losses

| Ticker | Entry | R | $ | Note |
|---|---|---|---|---|
| NVRI | 2026-04-10 | −3.28R | −$6,644 | Gap, small-cap |
| WDAY | 2023-09-11 | −2.01R | −$2,068 | Gap, earnings |
| DRI | 2022-11-28 | −1.95R | −$2,766 | Gap |
| PM | 2025-06-12 | −1.62R | −$1,377 | Gap |
| ZBH | 2023-06-26 | −1.39R | −$1,691 | Gap |

Gap events persist. CRM dropped out of the top-5 worst (didn't enter), NVRI loss is larger in $ due to bigger position size.

### Entry Clustering

| Date | Entries | Closed P&L |
|---|---|---|
| 2022-11-28 | 3 | −$1,257 |
| 2023-09-11 | 3 | −$4,587 |
| 2024-08-16 | 3 | +$2,620 |
| 2024-11-13 | 3 | −$1,347 |
| 2025-05-05 | 3 | +$2,441 |
| 2026-01-29 | 3 | −$815 |

Fewer clusters (6 vs 8 in Run 1) — the tighter open-risk cap throttles simultaneous entries. Longest stop-hit streak: **11 trades**.

### Key Findings

1. **Capacity compression is the core problem.** Raising `max_position_risk_pct` from 1.25% to 1.5% while cutting `max_open_risk_pct` from 10% to 9% reduces max concurrent positions from ~8 to ~6. This rejected 34 additional entries and cost the run ~$20,000 in missed winners.

2. **Larger sizing alone does not compensate.** Dollar P&L per winner is higher (AEVA: $6,771 → $7,436; MPC: $4,681 → $5,945), but the trade count is too thin — 34 fewer closed trades eliminates most of the gain.

3. **The +3R tail was halved.** 10 big-winner trades in Run 1, only 6 here. These are not different signals — they are the same setups that simply never got filled because the budget was exhausted.

4. **Drawdown increased.** 24.7% → 27.3% despite fewer trades, because each loss is now proportionally larger.

5. **If sizing is to be increased, the aggregate cap must increase too.** The right experiment would be max_position_risk_pct 1.5% with max_open_risk_pct kept at 10% (or raised to 12%), preserving ~6–8 concurrent positions. That preserves trade count while giving each winner more size.

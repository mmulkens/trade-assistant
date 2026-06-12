# Walk-Forward Simulation Runs — Summary 📊
*Session: 2026-06-08 / 2026-06-09 · Universe: 514 tickers · Period: Oct 2021 → Jun 2026*

---

## 📖 How to read these results

**R (Risk Multiple)** — every trade is sized so the distance from entry to stop equals exactly 1R
of portfolio risk (e.g. 1% of $100k = $1,000). A +2R win means the trade made twice the amount
that was at risk. A -1R loss means you lost exactly what you risked. This normalises results across
different stock prices and volatilities.

**Expectancy** — the average result per trade, in R. Calculated as:
> `(win rate × avg win R) + (loss rate × avg loss R)`

A positive expectancy means the strategy makes money over many trades on average. +0.5R means
every trade is worth half your risk unit in expected value. Negative expectancy means the strategy
loses money systematically — no amount of sizing fixes a negative-expectancy strategy.

**Win rate** — how often a closed trade is profitable. A strategy can be profitable with a sub-50%
win rate if the average win is large enough relative to the average loss (see Strategy D).

**stop_hit vs trail_stop** — how positions exit. `stop_hit` = price hit the hard stop, trade closed
at a loss (or small gain on the rare breakeven stop). `trail_stop` = position ran far enough to
trigger the trailing stop mechanism, typically a multi-R winner. A high trail_stop % is healthy.

**Hard cap** — if the structural stop (swing low below entry) is further than `stop_hard_cap_pct`%
from entry, the stop is forced to the cap. This keeps individual losses bounded but places the stop
inside the natural noise zone, causing premature stop-outs. A recurring problem in Strategy B.

---

## 🗺️ All runs at a glance

| # | Strategy | Return | Trades | Win Rate | Exp. | Key change |
|---|----------|--------|--------|----------|------|-----------|
| 1 | B — base config | −6.3% | 150 | 42.0% | −0.022R | Baseline |
| 2 | B — adjusted | −13.3% | 232 | 38.8% | −0.048R | Wider stops, longer hold |
| 3 | B — RS filter | −8.3% | 216 | 41.2% | −0.027R | RS line filter added |
| 4 | C — pre-breakout | −0.9% | 155 | 43.9% | **+0.037R** | First positive expectancy |
| 5 | D — VCP breakout | +29.3% | 26 | 53.8% | **+0.680R** | MACD removed, tight VCP gates |
| 6 | D — loosened gates | **+38.2%** | 47 | 46.8% | **+0.600R** | More trades, wider open risk |

---

## 1️⃣ Strategy B — Base Config

**What it does:** Enters stocks that close above their 50-day highest high for the first time,
with MACD confirmation and 1.5× volume on the breakout bar. Pure price-and-momentum breakout.

### Parameters
| Param | Value |
|-------|-------|
| `max_position_risk_pct` | 1.5% |
| `max_open_risk_pct` | 8.0% |
| `stop_hard_cap_pct` | 8.0% |
| `min_position_risk_pct` | 0.3% |
| `time_limit_days` | 7 |

### Results
| Metric | Value |
|--------|-------|
| 📈 Return | −6.3% |
| 🔢 Trades | 150 closed |
| 🎯 Win rate | 42.0% (63W / 87L) |
| 💚 Avg win | +1.55R |
| 🔴 Avg loss | −1.16R |
| ⚡ Expectancy | **−0.022R** |
| 🛑 stop_hit | 85 (56.7%) |
| 🏃 trail_stop | 65 (43.3%) |

### 🏆 Top 5 winners
| Ticker | Entry | Exit | R |
|--------|-------|------|---|
| CRWD | 2023-10-09 | 2024-01-02 | +4.75R |
| HWM | 2023-11-14 | 2024-03-08 | +4.15R |
| PDD | 2023-10-09 | 2024-01-17 | +3.65R |
| WSM | 2023-09-26 | 2024-01-03 | +3.09R |
| JNJ | 2025-11-18 | 2026-03-05 | +2.79R |

### 💀 Bottom 5 losers
| Ticker | Entry | Exit | R | Note |
|--------|-------|------|---|------|
| ROL | 2026-02-12 | 2026-02-12 | −2.96R | Same-day gap-down |
| DELL | 2024-05-30 | 2024-05-31 | −2.55R | Next-day gap |
| DG | 2022-04-07 | 2022-05-18 | −1.58R | Early 2022 breakdown |
| MA | 2022-01-31 | 2022-02-24 | −1.28R | Pre-regime-filter |
| WMB | 2024-07-22 | 2024-07-25 | −1.15R | Quick reversal |

> **Key finding:** 7-day time limit cuts winners too early (avg +1.55R vs the 2R target). The
> hard cap at 8% places the stop inside the natural noise zone for breakouts — 56.7% of exits are
> stop-hits. Slightly negative expectancy across the full period.

---

## 2️⃣ Strategy B — Adjusted Config

**What changed:** Lowered position risk to 1%, raised hard cap to 10%, extended hold to 28 days.
Goal was to let winners run longer while keeping individual losses smaller.

### Parameters
| Param | Value |
|-------|-------|
| `max_position_risk_pct` | 1.0% |
| `max_open_risk_pct` | 8.0% |
| `stop_hard_cap_pct` | 10.0% |
| `min_position_risk_pct` | 0.5% |
| `time_limit_days` | 28 |

### Results
| Metric | Value |
|--------|-------|
| 📈 Return | −13.3% |
| 🔢 Trades | 232 closed |
| 🎯 Win rate | 38.8% (90W / 142L) |
| 💚 Avg win | +1.69R |
| 🔴 Avg loss | −1.15R |
| ⚡ Expectancy | **−0.048R** |
| 🛑 stop_hit | 139 (59.9%) |
| 🏃 trail_stop | 93 (40.1%) |

### 🏆 Top 5 winners
| Ticker | Entry | Exit | R |
|--------|-------|------|---|
| VST | 2023-09-08 | 2024-04-16 | +10.05R |
| KMI | 2024-07-19 | 2024-12-03 | +5.26R |
| TPR | 2024-11-15 | 2025-03-04 | +3.90R |
| FOX | 2024-08-07 | 2025-01-21 | +3.62R |
| DUK | 2024-04-22 | 2024-09-19 | +3.26R |

### 💀 Bottom 5 losers
| Ticker | Entry | Exit | R | Note |
|--------|-------|------|---|------|
| ROL | 2026-02-12 | 2026-02-12 | −2.96R | Same-day gap-down (recurring) |
| ULTA | 2024-03-14 | 2024-03-15 | −2.34R | Next-day gap |
| CF | 2025-06-12 | 2025-08-07 | −1.90R | Multi-week grind-down |
| TPR | 2025-08-14 | 2025-08-14 | −1.87R | Same-day gap |
| DELL | 2024-05-30 | 2024-05-31 | −2.04R | Next-day gap |

> **Key finding:** More trades + wider stops = *worse* results. The `min_position_risk_pct: 0.5%`
> combined with a wider open-risk budget meant the system more often entered with a full risk
> budget and then stalled at capacity — causing more `below_min_position_size` rejections
> *and* more stop-hits. Expectancy worsened. The problem is structural, not parametric.

---

## 3️⃣ Strategy B — RS Line Filter

**What changed:** Added a mandatory RS line filter. The stock's Relative Strength line (price /
benchmark) must be within 5% of its own 52-week high at breakout time. Stocks with declining RS
were being bought as they broke out in absolute terms but were already losing ground to the market.

### Parameters
Same as Run 2, plus:
| Param | Value |
|-------|-------|
| `rs_52wk_high_pct` | 5% |
| Benchmark | mandatory (was optional) |

### Results
| Metric | Value |
|--------|-------|
| 📈 Return | −8.3% |
| 🔢 Trades | 216 closed |
| 🎯 Win rate | 41.2% (89W / 127L) |
| 💚 Avg win | +1.53R |
| 🔴 Avg loss | −1.12R |
| ⚡ Expectancy | **−0.027R** |
| 🛑 stop_hit | 123 (56.9%) |
| 🏃 trail_stop | 93 (43.1%) |

### 🏆 Top 5 winners
| Ticker | Entry | Exit | R |
|--------|-------|------|---|
| KMI | 2024-07-19 | 2024-12-03 | +5.26R |
| CBOE | 2023-08-07 | 2023-12-06 | +3.68R |
| PLTR | 2024-08-12 | 2024-10-31 | +3.55R |
| CNP | 2021-12-06 | 2022-04-25 | +3.42R |
| VTR | 2024-08-02 | 2024-09-19 | +2.82R |

### 💀 Bottom 5 losers
| Ticker | Entry | Exit | R | Note |
|--------|-------|------|---|------|
| CAH | 2025-06-13 | 2025-08-12 | −2.27R | Multi-week grind |
| CF | 2025-06-12 | 2025-08-07 | −1.90R | Multi-week grind |
| TRV | 2024-02-21 | 2024-04-17 | −1.61R | Slow reversal |
| AZN | 2023-04-19 | 2023-07-03 | −1.62R | Extended breakdown |
| MRSH | 2021-10-18 | 2022-01-27 | −1.22R | Early run loss |

> **Key finding:** RS filter worked — win rate +2.4pp, expectancy improved by 44% (−0.048 → −0.027R).
> Still negative, but the gap to breakeven narrowed to ~1pp of win rate. The filter removed setups
> where the stock was breaking out in price but already losing vs. the market — a subtle but real
> quality signal. VST (+10R from Run 2) was filtered out by the RS check.

---

## 4️⃣ Strategy C — VCP Pre-Breakout

**What it does:** Enters *before* the breakout, while price is still inside the base — within 5%
below the 50-day pivot. Requires MACD confirmation plus all four VCP quality gates (structure
compression, accumulation character, volume dry-up, RS leadership). Tighter stop geometry because
the structural swing low is still nearby inside the base.

### Parameters (added for VCP gates)
| Param | Value |
|-------|-------|
| `structure_compression_max` | 0.35 |
| `down_vol_share_max` | 0.40 |
| `pivot_dryup_max` | 0.70 |
| `rs_52wk_high_pct` | 5% |
| `vcp_proximity_pct` | 5% |
| `max_position_risk_pct` | 1.0% |
| `stop_hard_cap_pct` | 10.0% |

### Results
| Metric | Value |
|--------|-------|
| 📈 Return | −0.9% |
| 🔢 Trades | 155 closed |
| 🎯 Win rate | 43.9% (68W / 87L) |
| 💚 Avg win | +1.60R |
| 🔴 Avg loss | −1.19R |
| ⚡ Expectancy | **+0.037R** ✅ |
| 🛑 stop_hit | 87 (56.1%) |
| 🏃 trail_stop | 68 (43.9%) |

### 🏆 Top 5 winners
| Ticker | Entry | Exit | R |
|--------|-------|------|---|
| PLTR | 2024-10-29 | 2025-01-08 | +5.06R |
| GEV | 2025-05-06 | 2025-08-19 | +4.86R |
| MLM | 2023-12-27 | 2024-04-10 | +3.97R |
| WAB | 2024-03-11 | 2024-06-03 | +3.75R |
| NEM | 2025-08-13 | 2025-10-17 | +3.19R |

### 💀 Bottom 5 losers
| Ticker | Entry | Exit | R | Note |
|--------|-------|------|---|------|
| PANW | 2024-01-30 | 2024-02-21 | −3.19R | Gap-down through stop |
| PSKY | 2025-07-23 | 2025-07-31 | −2.14R | Gap-down through stop |
| DRI | 2022-11-28 | 2022-12-16 | −1.95R | Base failure |
| TER | 2026-04-21 | 2026-04-29 | −1.68R | Quick reversal |
| COF | 2025-12-29 | 2026-01-12 | −1.58R | Base broke down |

> **Key finding:** First strategy with positive expectancy — a genuine milestone. Pre-breakout
> entry geometry is doing the work: tighter stops produce a better R/R even at a similar win rate.
> The two big losses (PANW −3.19R, PSKY −2.14R) are structural gap-down risk — holding inside a
> base overnight means the stock can gap through the stop on earnings or macro events. No easy fix.
> Return is near flat because 1% position risk × 155 trades with modest individual R's doesn't
> compound fast.

---

## 5️⃣ Strategy D — VCP Breakout (tight gates)

**What it does:** The same breakout trigger as Strategy B (close above 50-day high, fresh, 1.5×
volume) but every signal must also pass all four VCP quality gates. MACD intentionally removed —
empirical testing showed it changed expectancy by <0.04R while blocking valid breakouts where
MACD lagged the price expansion.

**Why MACD was removed:** Systematic experiments showed each individual gate added only 1-2 trades.
`pivot_dryup_max` loosened from 0.70 → 0.80 added *10 trades alone* and was the dominant
bottleneck. MACD was a separate experiment — removing it had negligible expectancy impact.

### Parameters
| Param | Value |
|-------|-------|
| `max_position_risk_pct` | 1.5% |
| `max_open_risk_pct` | 6.0% |
| `stop_hard_cap_pct` | 15.0% |
| `structure_compression_max` | 0.40 |
| `down_vol_share_max` | 0.40 |
| `pivot_dryup_max` | 0.80 |
| `rs_52wk_high_pct` | 5% |
| MACD | ❌ removed |

### Results
| Metric | Value |
|--------|-------|
| 📈 Return | +29.3% |
| 🔢 Trades | 26 closed |
| 🎯 Win rate | 53.8% (14W / 12L) |
| 💚 Avg win | +2.31R |
| 🔴 Avg loss | −1.22R |
| ⚡ Expectancy | **+0.680R** ✅ |
| 🛑 stop_hit | 12 (46.2%) |
| 🏃 trail_stop | 14 (53.8%) |

### 🏆 Top 5 winners
| Ticker | Entry | Exit | R |
|--------|-------|------|---|
| GE | 2023-12-01 | 2024-04-02 | +8.71R |
| OKE | 2024-08-30 | 2024-11-25 | +5.45R |
| ANET | 2021-10-27 | 2021-12-02 | +2.68R |
| RCL | 2023-05-18 | 2023-08-11 | +2.38R |
| IP | 2024-05-24 | 2024-12-09 | +1.99R |

### 💀 Bottom 5 losers
| Ticker | Entry | Exit | R | Note |
|--------|-------|------|---|------|
| SW | 2024-05-24 | 2024-06-14 | −2.33R | Slow grind-down (recurring) |
| CME | 2025-06-02 | 2025-06-06 | −1.13R | Standard stop |
| GDDY | 2024-09-03 | 2024-09-03 | −1.15R | Same-day gap |
| ECL | 2024-09-03 | 2024-12-18 | −1.13R | Standard stop |
| ALL | 2024-11-22 | 2024-12-18 | −1.12R | Standard stop |

> **Key finding:** VCP gates are doing serious work. 26 trades from the same 514-ticker universe
> that produced 216–232 Strategy B signals — a 90% rejection rate that keeps only the cleanest
> setups. Expectancy jumps from −0.027R (B with RS filter) to +0.680R. Raising the hard cap to
> 15% dropped stop_hit below 50% for the first time. The tradeoff: 26 trades over 4 years is
> statistically thin — the result is real but the confidence interval is wide.

---

## 6️⃣ Strategy D — Loosened Gates (final)

**What changed:** Loosened dry-up and accumulation gates to unlock more trades. Lowered position
risk but widened open risk — more concurrent positions, less per-trade dollar risk.

### Parameters (changes from Run 5)
| Param | Before | After |
|-------|--------|-------|
| `max_position_risk_pct` | 1.5% | **1.25%** |
| `max_open_risk_pct` | 6.0% | **10.0%** |
| `stop_atr_multiplier` | 2.5 | **2.0** |
| `stop_hard_cap_pct` | 15.0% | **12.0%** |
| `pivot_dryup_max` | 0.80 | **0.85** |
| `down_vol_share_max` | 0.40 | **0.45** |

### Results
| Metric | Value |
|--------|-------|
| 📈 Return | **+38.2%** 🏆 |
| 🔢 Trades | 47 closed |
| 🎯 Win rate | 46.8% (22W / 25L) |
| 💚 Avg win | +2.61R |
| 🔴 Avg loss | −1.17R |
| ⚡ Expectancy | **+0.600R** ✅ |
| 🛑 stop_hit | 25 (53.2%) |
| 🏃 trail_stop | 22 (46.8%) |

### 🏆 Top 5 winners
| Ticker | Entry | Exit | R |
|--------|-------|------|---|
| VRT | 2023-05-23 | 2023-09-26 | +11.23R |
| GE | 2023-12-01 | 2024-04-02 | +8.71R |
| OKE | 2024-08-30 | 2024-11-25 | +5.45R |
| ECL | 2023-12-01 | 2024-04-04 | +3.66R |
| IP | 2024-05-24 | 2024-12-09 | +2.43R |

### 💀 Bottom 5 losers
| Ticker | Entry | Exit | R | Note |
|--------|-------|------|---|------|
| SW | 2024-05-24 | 2024-06-14 | −2.33R | Slow grind-down (3rd run, same trade) |
| NTRS | 2024-11-26 | 2024-12-11 | −1.16R | Standard stop |
| CME | 2025-06-02 | 2025-06-06 | −1.13R | Standard stop |
| GDDY | 2024-09-03 | 2024-09-03 | −1.17R | Same-day gap |
| PM | 2025-06-02 | 2025-07-22 | −1.10R | Standard stop |

> **Key finding:** Best result of the session — +38.2% with +0.600R expectancy over 47 trades.
> The target of 40–50 trades was hit. Wider `max_open_risk` (10%) let the big winners (VRT, GE,
> OKE) run concurrently and compound against larger deployed capital. The expectancy dip from
> 0.680R to 0.600R is the expected cost of loosening gates — acceptable tradeoff.
>
> ⚠️ **Watch:** SW is the worst loss in *three consecutive runs* — same entry, same outcome.
> The VCP gates consistently pass this setup and it consistently fails. Worth isolating as a
> failure pattern. Also: Sep 2024 saw four simultaneous losers (GDDY, ECL, GRMN, TT, all entered
> 2024-09-03) — correlation risk when open risk is widened.

---

## 🔬 Strategy evolution at a glance

```
Strategy B (base)     →  −0.022R  ❌  90% of signals rejected by risk layer; hard cap stop wrong
Strategy B (wider)    →  −0.048R  ❌  More trades, same problem; widening made it worse
Strategy B (RS line)  →  −0.027R  ❌  Right direction (+44% improvement), still sub-zero
Strategy C (pre-BO)   →  +0.037R  ✅  First positive expectancy; pre-breakout geometry works
Strategy D (tight)    →  +0.680R  ✅  VCP gates transform quality; only 26 trades
Strategy D (loose)    →  +0.600R  ✅  Trade count doubles; expectancy holds; best return
```

The jump from Strategy B → D is not incremental tuning — it's a qualitative filter that changes
*which* breakouts are taken. The RS line filter helped B but couldn't fix the underlying issue:
B takes every breakout that passes a momentum check; D only takes breakouts from stocks that
have already spent weeks compressing in a tight, well-accumulated, volume-dry base.

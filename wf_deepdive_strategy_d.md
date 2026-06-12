# Strategy D — Deep-Dive Analysis
*Runs: D_run1 (26 trades, +29.3%) vs D_run2 (47 trades, +38.2%)*
*Universe: 514 tickers · Period: Oct 2021 → Jun 2026*

---

## ⚠️ Two analytical corrections upfront

Before findings, two errors made during live analysis need calling out.

**1. MRK is not a ghost trade.**
The initial report flagged MRK's 459-day hold as a data bug because `stop_price` in `wf_positions`
appeared above entry ($117.43 vs entry $99.60). This was a misread of what the field stores.
`stop_price` in `wf_positions` is updated to the **trailing stop level at the time of exit** — not
the initial structural stop. The `wf_signals` record confirms the real initial stop was **$89.54**
(9.65% below entry, `stop_type: swing_low`). MRK ran from $99 through 2023, the ATR trailing stop
followed the price upward to $117.43, and when MRK fell to $115.91 in March 2024 the trail
triggered. Legitimate 459-day +1.68R trade. Not a bug.

**2. The "extreme stop distances" (643%+) were a ×100 display bug.**
`stop_pct` in `wf_signals` is stored as a plain percentage (e.g. `9.6531` = 9.65%). The diagnostic
query multiplied this by 100 again, producing false alarms like "643%". Actual stop distances on
the 2022-11-30 skipped signals: AON 6.44%, FDS 6.65%, OMC 6.82%, SBUX 6.95%, ABBV 6.96%,
OKE 7.93%, APO 12.00% (hard_cap). All completely normal. Cache data confirmed.

---

## 📅 Entry clusters — the regime filter is the swing variable

The simulation has two major simultaneous-entry events. Both peak at 7-8 concurrent positions.
The outcome is entirely determined by regime quality — not position count.

### 💀 Dec 2022 cluster — 7 losses, ~$11k portfolio hit

| Ticker | Entry | Exit | R | Note |
|--------|-------|------|---|------|
| CTAS | 2022-12-01 | 2023-01-05 | −1.13R | |
| MRSH | 2022-12-01 | 2022-12-19 | −1.11R | |
| NDAQ | 2022-12-01 | 2022-12-09 | −1.11R | |
| IT | 2022-12-01 | varies | −1.10R | |
| AIG | 2022-12-01 | varies | −1.10R | |
| GIS | 2022-12-01 | varies | −1.08R | |
| COST | 2022-12-01 | 2022-12-01 | −1.14R | same-day gap |
| MRK | 2022-12-01 | 2024-03-04 | +1.68R | 15-month survivor |

```
2022-11-21   $102,976   [0 open]   ← portfolio at local high
2022-12-06   $101,513   [7 open]   ← 8 VCP setups fire simultaneously
2022-12-20   $  98,658   [5 open]   ← positions stopping out
2023-01-05   $  95,793   [3 open]
2023-01-20   $  94,408   [2 open]
2023-02-17   $  91,732   [2 open]   ← trough, −$11k from pre-cluster peak
```

**Root cause:** The S&P 500 briefly crossed above its 200 EMA in late November 2022 during the
bear market bottoming process. The regime filter cleared. Eight accumulated VCP setups fired at
once. The market failed the breakout and rolled back, stopping 7 of 8. The 200 EMA regime filter
is a lagging indicator by design — it allows false positives during brief relief rallies within a
downtrend. This is not a parameter issue; it's an architectural one.

**Why 7 signals were also skipped that same day (2022-11-30):**
Seven additional VCP signals (AON, FDS, OMC, SBUX, ABBV, OKE, APO) fired with valid 6-12% stop
distances but were skipped by the risk layer. The 8 entering signals had already consumed ~8.75%
of the 10% open risk budget. The remaining ~0.019% available per additional signal was below the
0.5% minimum position threshold. This is the risk layer working correctly — it protected capital
by blocking the 9th, 10th, 11th... simultaneous entry.

**Cost of this cluster:** approximately $8,000 (8% of starting portfolio).

---

### 🌟 Nov/Dec 2023 cluster — 7 winners, +$25k

| Ticker | Entry | Exit | R | |
|--------|-------|------|---|-|
| KKR | 2023-11-30 | 2024-02-21 | +1.94R | ✅ |
| INTU | 2023-11-30 | 2024-01-02 | +0.88R | ✅ |
| APH | 2023-12-01 | 2024-01-02 | +2.67R | ✅ |
| GE | 2023-12-01 | 2024-04-02 | +8.71R | ✅ |
| ECL | 2023-12-01 | 2024-04-04 | +3.66R | ✅ |
| IT | 2023-12-01 | 2023-12-15 | +0.43R | ✅ |
| MSI | 2023-12-01 | 2024-02-09 | −1.24R | ❌ |

```
2023-11-30   $106,960   [3 open]   ← first entries
2023-12-14   $106,960   [8 open]   ← peak concurrency, all gains still unrealised
2024-01-16   $110,605   [4 open]   ← early exits (INTU, IT) confirmed positive
2024-04-11   $131,811   [2 open]   ← GE and ECL trail out: +$25k jump
```

The same mechanism — multiple simultaneous VCP entries in a genuine bull window — produced
6× winners instead of 7× losers. The 2023 cluster is why widening `max_open_risk` from 6% to
10% improved overall return: you need the capacity deployed when the good windows arrive.
The risk is symmetric — you get the full benefit in Dec 2023 and the full cost in Dec 2022.

**Same-day skips for this cluster (2023-11-30):**
WMB (stop 5.82%) and WDC (stop 6.38%) were both valid setups but blocked — budget was nearly
full with the 7 entries. These were the missed opportunities in the goldmine week.

---

## 🔬 MRK: 459 days, +1.68R — capital efficiency or dead weight?

**The trade is legitimate.** Full reconstruction:

| Field | Value |
|-------|-------|
| Signal date | 2022-11-30 (breakout from Nov rally) |
| Entry | 2022-12-01 @ $99.60 |
| Initial stop | $89.54 (swing_low, 9.65% below entry) |
| Risk per trade | $1,282 (1.25% of $102k) |
| MRK trajectory | Grind from $100 → $120+ through 2023 |
| Trailing stop at exit | $117.43 (ATR trail followed price up) |
| Exit | 2024-03-04 @ $115.91 (gap below trail) |
| Result | +1.68R ($2,151) |

MRK rose steadily from $99 to above $120 through 2023, then gave back ~$5 before the trailing
stop caught it. The +1.68R result is real — but the question is whether holding for 15 months
to make 1.68R is the best use of that risk slot. Compare to GE in the same portfolio:
GE held 123 days for +8.71R — 3.5× the R in one-third the time.

**Why the trailing stop didn't capture more of the MRK move:**
MRK is a low-volatility stock. ATR for MRK circa 2023 is roughly $1.50-2.00/day. The position
manager uses `low_multiplier: 2.0` for the low-volatility ATR bucket. Trailing stop distance =
2.0 × $1.75 ≈ $3.50. With MRK at its peak near $122, the trail would be at $118.50. When MRK
fell from $122 back to $115.91 it dropped $6 — just enough to breach the $117.43 trail, exiting
at $115.91 on a gap-down day.

The trail did its job. The capital efficiency question is valid but not fixable with the current
architecture without a time-based exit rule.

---

## ⏳ Trail stop: small winners tying up capital

Seven `trail_stop` exits at less than +1.5R in D_run2:

| Ticker | Days held | Exit R | R/day |
|--------|-----------|--------|-------|
| IT | 14d | +0.43R | 0.031 |
| EBAY | 22d | +0.62R | 0.028 |
| INTU | 33d | +0.88R | 0.027 |
| WYNN | 42d | +0.68R | 0.016 |
| CTVA | 39d | +1.05R | 0.027 |
| JBL | 44d | +1.05R | 0.024 |
| FICO | 48d | +0.95R | 0.020 |

These are not losses — but they tie up risk budget for 3-7 weeks at sub-1R returns. Combined: 7
slots × average 35 days = 245 position-days. The skipped signals on 2023-11-30 (WMB, WDC) were
blocked partly because this budget was occupied.

**The mechanism:** once a position reaches +1.5R, the stop moves to breakeven and the ATR trail
takes over. Below +1.5R, the original structural stop is still active. A stock that grinds to
+0.8R and then slowly rolls sideways stays alive until either the structural stop gets hit (rare)
or it drifts high enough to trigger the ATR trail. There is no time-based mechanism to exit a
stagnant position.

**Proposed fix:** progress timeout. If a position has been held >20 trading days (~4 weeks)
without clearing +1.5R, exit at market. This recycles capital into fresh setups instead of
waiting for a sideways stock to make a decision. The exit would capture whatever the current
P&L is at the time (small gain or near-zero) rather than waiting for the trail to catch it.

---

## 📊 R distribution — what the shape tells you

```
D_run2 (47 closed trades):

  < −1.5R        ▌          1   SW: slow grind-down, the one multi-R loss
  −1.5R to −1R   ████████████████████████  24  tight cluster; stop mechanic is consistent
  −1R to 0       (empty)    0   ← trail-to-breakeven working: no winners that become losers
  0 to +1R       █████      5   small trail exits (see above)
  +1R to +2R     ████████   8   
  +2R to +4R     ██████     6   
  > +4R          ███        3   VRT +11.23R / GE +8.71R / OKE +5.45R
```

**Three things this shape tells you:**

1. **The zero in −1R to 0 is the trail-to-breakeven mechanism working.** Once a position reaches
   +1.5R, the stop moves to entry. You cannot lose on a winner. Any position that clears +1.5R
   exits positive. This creates a clean binary: you either lose ~1R or you make something positive.

2. **24 of 25 losses land between −1R and −1.5R.** The VCP gates don't prevent losses — they
   prevent *big* losses. The stop mechanic is consistent and well-calibrated. SW (−2.33R, a
   slow grind-down over 21 days rather than a clean stop-hit) is the only exception.

3. **The right tail carries the entire strategy.** VRT + GE + OKE = +25.4R combined. The other
   44 trades net approximately +2.8R combined. Without those 3 outlier wins, the strategy breaks
   even at best. This is a power-law payoff structure — you must let winners run. Any mechanism
   that caps gains (e.g. a fixed-target exit, a time-limit on winners) destroys the math.

---

## 📉 Sep 2024 cluster — correlated drawdown under wide open risk

Five entries on 2024-09-03. Four lost. Equity went flat for 6 weeks:

```
2024-08-29   $130,065   [1 open]   ← local high
2024-09-13   $124,544   [4 open]   ← GDDY, ECL, TT, GRMN all stopped out quickly
2024-09-27   $124,544   [4 open]   ← 4 positions still open, none moving
2024-10-11   $124,544   [4 open]   ← still flat (!)
2024-10-25   $124,544   [4 open]   ← still flat
```

The remaining 4 positions were alive but making no progress — a 6-week capital lockup. The
equity curve flatlines exactly because the 4 open positions were individually below their own
watermarks — no stop-hits (position still alive), no gains (not yet trailable), just occupying
the open risk budget.

**Why this happens with 10% open risk:** widening the budget from 6% to 10% means you can hold
up to 8 simultaneous positions. In a sector rotation that hits multiple VCP setups in the same
entry week, you get correlated losses. The Dec 2022 cluster was the same dynamic at 6% — both
configs suffer the same structural issue, just at different scales.

**Proposed mitigation:** a **max same-day (or same-week) entries cap**, e.g. 2-3 new entries per
day regardless of budget availability. This reduces the correlation surface without changing the
total risk capacity. The tradeoff: in the Nov 2023 goldmine week, a 3-per-day cap would have
blocked some entries — but those were 7 entries over 2 days, so a 3/day cap would still allow 6.

---

## 🛑 Stop type breakdown

| Type | D_run1 | D_run2 |
|------|--------|--------|
| `swing_low` | 19 | 41 |
| `atr_floor` | 7 | 3 |
| `hard_cap` | 0 | 4 |

**D_run2 reintroduced 4 hard-capped stops** (vs zero in D_run1 which had 15% cap). The 12% cap
in D_run2 is catching: ABNB (structural stop 12.4%), PHM (9.5%), EPAM (8.5%), GIS (9.1%).
All 4 exited at `stop_hit`. The VCP base for these names required more room than the cap allows.
Raising the cap back to 15% would restore natural stop geometry for these 4 at the cost of
slightly larger individual losses.

Alternatively: remove the hard cap entirely and control loss size through **position sizing**
(risk $X per trade regardless of stop distance — a wide stop just means fewer shares). This is
the architecturally correct approach. The hard cap is a blunt instrument that places the stop
where it doesn't belong.

---

## 💡 Improvement roadmap

| Priority | Mechanism | What it fixes | Complexity |
|----------|-----------|---------------|-----------|
| 🔴 High | **Secondary regime filter** (S&P above 50 EMA as well as 200) | Dec 2022 cluster — prevents ~8 simultaneous entries in bear relief rallies | Low — one extra condition in `_market_regime()` |
| 🟡 Medium | **Progress timeout** (exit if <+1.5R after 20 trading days) | 7 small winners tying up capital for 3-7 weeks | Medium — adds time-tracking to SimPM |
| 🟡 Medium | **Same-day entry cap** (max 2-3 entries per calendar day) | Sep 2024 and Dec 2022 correlated clusters | Low — add counter to WF runner |
| 🟢 Low | **Remove hard cap, use shares-based sizing** | ABNB/PHM/EPAM stops placed inside noise zone | High — requires risk layer rework |
| 🟢 Low | **Tighten trail after 90d / <2R** | MRK-style 15-month grinds give back too much before exit | Medium — ATR multiplier step-down in SimPM |

The single highest-impact change is the **secondary regime filter**. The Dec 2022 cluster alone
cost ~$8k — more than 20% of the total profit in D_run1. One extra line in the regime check
would likely block similar false positives in future runs.

The second-highest impact is **progress timeout**. It doesn't recover losses (those exit at −1R
anyway) but it recycles capital faster, potentially giving the portfolio 1-2 additional fresh
entries per quarter that would otherwise have been blocked by stagnant positions.

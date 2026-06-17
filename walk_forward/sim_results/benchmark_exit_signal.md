# Benchmark MACD Exit Signal — Design & Empirical Validation

**Goal:** protect open positions during market-wide regime deterioration.  
The existing regime filter blocks *new entries* when S&P 500 falls below its EMA200/EMA50,
but does nothing to close positions already held. This document describes a complementary
mechanism — a fast MACD applied to the benchmark — that triggers a full portfolio exit
and entry halt when the market shows sustained downside momentum.

---

## The Problem It Solves

During the Dec 2025 → Apr 2026 drawdown (−20.8% peak-to-trough in the sim portfolio),
the worst cluster losses occurred on:

| Date | Stops hit | P&L |
|---|---|---|
| 2026-03-05 | 2 (KN, MRK) | −$4,536 |
| 2026-03-06 | 3 (FIBK, TPR, TER) | −$7,283 |

Individual stop losses are working correctly (each is bounded to ~−1.1R), but with 6–8
concurrent long positions in a correlated market, 2–3 per day hit simultaneously during
a sell-off, accumulating a portfolio-level drawdown that no single-position stop can prevent.

The fix: exit all open positions *before* stops are hit, at the first signal of sustained
broad-market deterioration.

---

## Signal Design

### Parameters

| Parameter | Value | Rationale |
|---|---|---|
| Fast EMA | 3, applied to **daily LOW** | Leads closes; highly responsive to intraday selling |
| Slow EMA | 21, applied to **daily LOW** | Medium-term baseline on lows |
| Signal line | EMA(3) of the MACD line | Smooths the fast oscillator; reduces single-bar noise |
| Input series | S&P 500 (`^GSPC`) daily LOW | Benchmark, not individual positions |
| Trigger | Signal line < 0 | Requires sustained MACD negativity, not just a bearish cross |

Using the **LOW** price (vs close) means the indicator catches intraday selling pressure
before it shows up in closing prices — providing an early warning.

Requiring the **signal line** (not the raw MACD) to be negative adds inherent lag:
the 3-period EMA of MACD must stay negative long enough to pull the signal below zero.
This filters out single-day spikes.

### Trigger Logic

```
MACD_line  = EMA(3, daily_low) − EMA(21, daily_low)    [on ^GSPC]
signal     = EMA(3, MACD_line)

EXIT_TRIGGER  : signal transitions from ≥ 0  →  < 0
RESUME_SIGNAL : signal transitions from < 0  →  ≥ 0
```

**On EXIT_TRIGGER:**
1. Exit all open positions at next-day open (market order).
2. Halt all new signal entries until RESUME_SIGNAL fires.

**On RESUME_SIGNAL:**
1. Re-enable new entries from the following trading day.
2. Do NOT automatically re-enter any previously closed positions.

---

## Empirical Validation — Full Available History

Data range: **2020-12-15 → 2026-06-12** (1,379 trading days, ~5.5 years)

### Episode Summary

| Category | Count | Avg duration | Avg worst drawdown during | Avg SPX return at end |
|---|---|---|---|---|
| All episodes | 33 | 13.6 days | −2.9% | +0.8% |
| Short (< 5 days) — noise | 9 | 2.3 days | −0.2% | **+2.0%** |
| Sustained (≥ 5 days) — signal | 24 | 17.6 days | −4.3% | +0.1% |

- **9 false positives** (signal < 5 consecutive days): avg max drawdown during these is only −0.2%,
  meaning there was nothing real to protect against. Sitting out costs an avg missed rally of **+2.0%**.
- **24 sustained episodes**: avg max drawdown of **−4.3%** during the episode. Exiting at the
  first trigger day avoids most of this. Market is roughly flat (+0.1%) by the time signal recovers,
  meaning the re-entry price is close to the exit price on average.

### Best Protection Events

| Trigger date | Duration | Max drawdown during | SPX at recovery |
|---|---|---|---|
| 2025-02-25 | 42 days | **−16.3%** (tariff crash) | −7.2% |
| 2022-04-12 | 34 days | **−11.3%** | −6.7% |
| 2022-08-29 | 40 days | **−11.3%** | −4.3% |
| 2026-02-27 | 28 days | **−7.8%** | −0.8% |
| 2022-01-10 | 21 days | **−7.4%** | −1.8% |

In each of these cases, exiting on the trigger day and holding cash avoids the bulk of the
drawdown and re-enters near or below the original exit price.

### Problem Period Detail (Dec 2025 → Apr 2026)

| Trigger date | Duration | Max DD | SPX at recovery | Classification |
|---|---|---|---|---|
| 2025-11-07 | 2 days | 0.0% | +1.8% | Noise |
| 2025-11-14 | 9 days | −2.9% | +1.7% | Sustained |
| 2025-12-18 | 1 day | 0.0% | +0.9% | Noise |
| 2026-01-21 | 3 days | 0.0% | +1.1% | Noise |
| 2026-02-04 | 5 days | −1.2% | +0.9% | Sustained |
| 2026-02-12 | 9 days | 0.0% | +1.1% | Sustained |
| **2026-02-27** | **28 days** | **−7.8%** | **−0.8%** | **The real one** |

The sell-off that drove the −20.8% portfolio drawdown came in two phases:
1. A choppy pre-selloff period (Nov 2025 → Feb 2026) with multiple short false triggers,
   each recovering within days. The positions that survived into Mar 2026 were correct to hold.
2. The big episode (Feb 27 → Apr 8, 2026) where 3+ stops were hit on consecutive days.
   Exiting on Feb 27 would have fully avoided the Mar 5–6 cluster losses.

---

## Known Trade-Off: False Positives

The 9 short episodes represent situations where the signal fires, exits positions, and the
market immediately recovers — meaning you sold for no reason and missed a +2.0% rally (avg).

At a $100k portfolio fully invested in 8 positions, a 2% missed rally on 8 long positions
≈ $2k opportunity cost per false positive. Over 5.5 years: 9 × $2k = ~$18k in missed gains.

This is the direct cost of the protective mechanism. Whether it pays for itself depends on
how much the sustained episodes save — which in the 2022 bear market and 2025 tariff crash
was material (−7% to −16% of SPX avoided during those windows).

### Mitigation Option: N-Day Confirmation

Require signal < 0 for **2 consecutive days** before triggering exit:
- Eliminates the 1-day spikes (e.g. 2021-06-21, 2025-12-18) with zero drawdown
- Delays the exit by 1 day on real events — acceptable given episodes typically run 15–40 days
- Does not change the classification of any episode from 5+ days

This has not been walk-forward tested yet and remains a suggested refinement.

---

## Implementation Notes

Two components need changes:

**Signal Engine / Regime module:**
- Compute `MACD_low` and `signal_low` on the benchmark alongside the existing EMA200/EMA50 regime check
- Emit a new regime state field: `benchmark_macd_exit: bool`

**Position Manager / Sim Executor:**
- On each simulation day, check `benchmark_macd_exit`
- If True and positions are open: generate market-exit orders for all open positions
- If True: suppress any new signal entries (in addition to regime filter)
- If False (recovered): resume normal signal processing

Exit price assumption: **next-day open** (conservative; avoids look-ahead on the trigger day's close).

---

## Status

- [x] Signal designed and parameters chosen
- [x] Empirically validated on full 5.5-year benchmark history
- [ ] Walk-forward simulation with exit mechanism implemented
- [ ] N-day confirmation variant tested
- [ ] Integrated into main design doc

---

# Chapter 2 — Per-Position Conditional Exit

## Motivation

Chapter 1 describes a portfolio-wide flush: when the benchmark MACD signal fires, exit
*all* open positions simultaneously. The question is whether a more surgical alternative
performs better — using the same signal as a per-position exit trigger, but only acting on
positions that are already in a loss at the moment the signal fires.

The logic: a position that is profitable when the market starts to deteriorate has already
proven itself and may continue to run. A position that is already in a loss when the signal
fires is at elevated risk of being stopped out during the downturn — exiting it early avoids
the stop hit and frees the capital.

---

## Analysis — Run 2 (bc07fdc1, 2025-01-02 → 2026-06-12, 90 trades)

For each position in Run 2, the first benchmark MACD trigger day that fell while the position
was open was identified. The stock's closing price on that trigger day was used to compute a
hypothetical exit P&L, compared to the actual exit P&L.

**50 positions** were open during at least one trigger day.

### Unconditional per-position exit (exit everything at trigger)

| | Count | Net P&L impact |
|---|---|---|
| Better to exit at trigger | 19 | +$28,671 saved |
| Worse to exit at trigger | 21 | −$43,396 cost |
| **Net** | | **−$14,725** |

Unconditional exit is a net negative. The signal cuts too many winners that happen to still
be open during a brief market wobble.

### Breakdown by episode type

The 33 trigger episodes divide cleanly into noise (< 5 consecutive days) and sustained (≥ 5 days):

| Episode type | Positions affected | Better exits | Net impact |
|---|---|---|---|
| Noise (< 5 days) | 24 | 9 | **−$21,307** |
| Sustained (≥ 5 days) | 16 | 10 | **+$6,582** |

The noise episodes are the problem — they fire and recover quickly, but an unconditional exit
has already sold positions that go on to hit trail-stops at significant profit.

### The clean split: exit reason vs position status at trigger

For sustained episodes only, every eventual outcome maps precisely to the position's
profit/loss status at the trigger day:

| Status at trigger | Eventual exit reason | Count | Net if exited at trigger |
|---|---|---|---|
| In a loss | stop_hit | 9 | **+$13,102 saved** |
| In a loss | trail_stop | 1 | −$1,949 (one exception) |
| In profit | stop_hit | 1 | +$4,066 (one exception: GOLF) |
| In profit | trail_stop | 5 | **−$8,637 cost** |

Positions in a loss at the trigger day → almost all go on to be stopped out.  
Positions in profit at the trigger day → almost all go on to trail-stop at further gain.

This is not coincidental: a position already in a loss when the market turns has lost both
directional support and the cushion to absorb further selling. A position in profit has
already moved in its favour and has the trail-stop tightening behind it.

### Conditional exit rule: only exit if currently in a loss

**Apply only during sustained episodes (≥ 5 consecutive trigger days). Exit only positions
with trigger-day P&L ≤ 0. Keep all positions showing a profit.**

| Scenario | Positions | Net impact |
|---|---|---|
| Sustained episode, in loss → EXIT | 10 | **+$11,153 saved** |
| Sustained episode, in profit → KEEP | 6 | −$4,571 avoided cost |
| Noise episode, in loss → EXIT | 7 | **−$17,762 cost** |
| Noise episode, in profit → KEEP | 17 | −$3,545 avoided cost |

The conditional rule works well for sustained episodes (+$11,153) but still fails on noise
episodes (−$17,762). Positions that are in a loss during a noise episode often recover — the
episode was a false alarm even at the individual position level.

---

## Solving the Noise Problem: N-Day Confirmation

The fundamental challenge: on Day 1 of a trigger, you cannot know whether the episode will
be sustained (15–42 days) or noise (1–4 days). The solution is a confirmation window.

**Rule: wait until signal has been negative for N consecutive days before acting.**

With N = 5:
- All 9 noise episodes end before Day 5 → zero false exits
- Sustained episodes: entry is delayed by 4 days into the episode, but episodes run 5–42 days,
  so most of the protection window is still available

### Feb 2026 episode under N = 5 confirmation

Episode start: 2026-02-27. With 5-day confirmation, action triggers on **2026-03-05**.

| Position | Status on 2026-03-05 | Rule says | Outcome |
|---|---|---|---|
| MRK | In a loss (triggered 02-27, stopped 03-05) | EXIT | Saved ~$2,246 |
| TPR | In a loss | EXIT | Saved ~$2,011 |
| TER | In a loss | EXIT | Saved ~$1,976 |
| TNK | In profit | KEEP | Correct — went on to trail-stop |
| GOLF | In profit | KEEP | **Miss** — eventually stopped at −$2,219 |

The confirmed conditional rule catches the three same-day Mar 5 stop-hits before they happen,
keeps TNK which recovers, and misses GOLF which looked fine on Day 5 but deteriorated later.
GOLF is the unavoidable failure case of any profit-based conditional filter.

---

## Design Decision: Portfolio-Wide vs Conditional Per-Position

| Approach | Mechanism | Advantage | Disadvantage |
|---|---|---|---|
| Portfolio-wide flush (Ch. 1) | Exit ALL positions on trigger | Catches GOLF and similar | Punishes winners for a market-wide event |
| Conditional per-position (Ch. 2) | Exit only loss-making positions after N-day confirmation | Preserves winners, surgical | Misses GOLF; requires confirmation delay |

Both approaches require the N-day confirmation window to eliminate noise episode false
positives. The difference is what happens to profitable positions when a real episode hits.

**The conditional approach is preferred** as a first implementation: it is more defensible
(you only exit positions that have already broken down), avoids selling winners into a
temporary market dip, and still catches the majority of the cluster-loss damage. GOLF-type
situations (profitable at day N, then collapses) are the residual risk and can be addressed
separately via tightened trail-stop logic.

---

## Updated Implementation Notes

**Signal Engine / Regime module** (unchanged from Ch. 1):
- Compute `MACD_low` and `signal_low` on benchmark daily lows
- Track consecutive negative signal days: `macd_regime_days: int`
- Emit `benchmark_macd_confirmed: bool` = True when `macd_regime_days >= N` (N = 5 recommended)
- Emit `benchmark_macd_active: bool` = True for the full duration of any triggered episode

**Position Manager / Sim Executor:**
- Each day `benchmark_macd_confirmed` becomes True: evaluate each open position
  - If position net P&L ≤ 0: exit at next-day open
  - If position net P&L > 0: retain; trail-stop logic continues normally
- While `benchmark_macd_active`: suppress new entries
- On recovery (`benchmark_macd_active` → False): resume new entries from next trading day

**Config parameter to add:**

```yaml
signal_engine:
  macd_regime_fast: 3          # Fast EMA period on benchmark lows
  macd_regime_slow: 21         # Slow EMA period on benchmark lows
  macd_regime_signal: 3        # Signal line EMA period
  macd_regime_confirm_days: 5  # Consecutive trigger days before acting
```

---

## Status

- [x] Signal designed (Ch. 1)
- [x] Empirically validated on benchmark history (Ch. 1)
- [x] Per-position analysis completed on Run 2 (90 trades, 50 affected positions)
- [x] Conditional exit rule validated: +$11,153 improvement on sustained episodes
- [x] N-day confirmation identified as required to eliminate noise episode false exits
- [x] Walk-forward simulation with conditional exit implemented (see Chapter 3)
- [ ] Sensitivity analysis on confirmation window (N = 1, 3, 5, 7)
- [ ] Integrated into main design doc

---

# Chapter 3 — Implementation

The signal is wired into the walk-forward pipeline as **two independent,
separately-toggleable mechanisms**, each with its own benchmark-MACD parameter
set and its own consecutive-negative-day threshold (`N`). Both compute the same
underlying indicator — the MACD signal line on the benchmark's daily **low** —
but serve different roles and can be tuned apart.

## Mechanism 1 — Market-regime gate (entry side)

A green/red light on new entries. When the benchmark MACD signal line has been
< 0 for `N` consecutive sessions, the light is **red** and no new positions are
opened that day, *in addition to* the existing EMA200/EMA50 regime classification
(both must be bullish to enter). It does not touch open positions — that is
Mechanism 2's job.

- **Where:** `SignalEngine._benchmark_macd_red()` ([signal_engine/engine.py](../../signal_engine/engine.py)),
  called from both `scan()` paths. On a red day `scan()` returns an empty signal
  list (same code path as "no strategy accepts the regime"), so the runner enters
  nothing.
- **Config:** `signal_engine.macd_regime_*` — these are the shared "general"
  benchmark-MACD params (the Report Generator's MACD panels read the same
  `macd_regime_fast/slow/signal`).

```yaml
signal_engine:
  macd_regime_filter: true        # enable/disable the regime gate
  macd_regime_fast: 3
  macd_regime_slow: 21
  macd_regime_signal: 3
  macd_regime_confirm_days: 1     # N — red after this many consecutive negative days
```

Side effect to be aware of: on a red day the signal queue is empty, so the
time-exit gate (which requires pending signals as an opportunity-cost proxy)
cannot fire. This is benign — when the market is red there is no opportunity
cost to time out a stalled position for, and Mechanism 2 handles the real risk.

## Mechanism 2 — Per-position drawdown protection (exit side)

When the (independently parameterised) benchmark signal is confirmed red, every
open position is evaluated against the rule validated in Chapter 2, **refined**
so winners are de-risked rather than merely held:

| Position state at a red signal | Action |
|---|---|
| Underwater (`close ≤ entry`) | Close at the bar close, `exit_reason='macd_exit'` |
| Winning (`close > entry`) | Ratchet stop up to `min(close − 1R, cost_floor)`, never lowered |

The ratchet re-anchors the stop to one R below the *current* price (capped at
break-even), so protection scales with the cushion the position has built:

- +0.4R → stop moves from −1.0R to **−0.6R** (remaining risk cut by 40%)
- +1.3R → `−1R + 1.3R = +0.3R`, capped at cost floor → **break-even**
- already trailing (≥ `trail_trigger_r`) → **no-op**: the cost-floor cap sits
  at/below the live trail, so the trail stays in charge

The two branches never collide: an underwater position cannot have an active
trail (the trail stop sits above entry, so a sub-entry price would already have
hit it), so the close branch only fires on not-yet-trailing positions, where
`risk_per_share` is still the original 1R.

- **Where:** computed in `SimPositionManager.evaluate()`
  ([walk_forward/sim_pm.py](../../walk_forward/sim_pm.py)) after the stop/trail
  block; the per-day red state is precomputed in
  `WalkForwardRunner._build_macd_protect_red()` and threaded through
  `driver.advance_one_bar()` ([walk_forward/driver.py](../../walk_forward/driver.py)).
  The Report Generator passes the `benchmark_macd_red=False` default, so trail
  replays for its charts are unaffected.
- **Config:** `position_manager.macd_protect_*` — its own independent set.

```yaml
position_manager:
  macd_protect_enabled: true
  macd_protect_fast: 3
  macd_protect_slow: 21
  macd_protect_signal: 3
  macd_protect_confirm_days: 1  # N — independent of the regime gate's N
```

## Shared primitives

- `indicators.macd_low_signal(df, fast, slow, signal)` — MACD signal line on the
  daily low.
- `indicators.sustained_negative(series, days)` — the consecutive-negative-day
  predicate both mechanisms threshold against (`days=1` = act immediately).

## Defaults & how to A/B test

Both mechanisms default to fast=3 / slow=21 / signal=3, **N=1** (act on the
first negative day — no confirmation). To reproduce the Chapter 2 finding that
confirmation matters, raise `confirm_days` (e.g. 5) and compare. To isolate one
mechanism, disable the other via its `*_filter` / `*_enabled` flag.

## Status (Chapter 3)

- [x] Both mechanisms implemented and unit-checked (close / ratchet / cap / disabled / not-red)
- [x] Regime gate verified red on 2026-02-27 → 03-06, green on 2025-12-01
- [ ] Full walk-forward A/B vs the Run 2 baseline (40.15%) — **next run**
- [ ] Confirmation-window sweep (N = 1, 3, 5, 7) once a baseline delta is known

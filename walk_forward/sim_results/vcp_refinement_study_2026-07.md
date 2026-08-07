# Strategy C (VCP) Refinement Study — 2026-07

A record of the attempts to squeeze more out of Strategy C (VCP pre-breakout) in
July 2026, so we don't repeat the dead ends. **Headline: one robust improvement
was found and adopted (an absolute terminal-tightness gate); an exhaustive,
out-of-sample-validated search then established that there is no further edge to
be had from entry-setup selection.** The VCP quality gates are *risk control*,
not *selection edge*.

All runs are Strategy C only, fast-signals path, 5-year window (sim_start
2021-07-20 → 2026-07-20, ^GSPC calendar), ~2,124-ticker US universe (survivorship
caveat: watchlist = today's membership, thinner pre-2020).

---

## 0. Starting point

**5y baseline** — run `481fcc06`: **+7.78%**, 39.1% win, PF 1.23, max DD 9.86%,
46 trades, expectancy +0.116R. A thin, regime-concentrated edge (2023 & 2025 carry
it; 2021 & 2024 bleed).

Diagnostics on the 46 entered trades showed **no entry gate separated winners from
losers** — the only faint signal was that winners entered slightly closer to the
pivot. (A first read that "hard-capped stops always lose" turned out to be a
tautology — grouping by the *final* trailed stop just re-labels "the trade went
up." Reclassifying by the *initial* stop showed 40/46 were hard-capped and that it
does not predict outcome. **Lesson: always classify by the initial stop.**)

---

## 1. WHAT WORKED — absolute terminal-tightness gate (ADOPTED)

`structure_compression` is a *ratio* (5d range / 20d range) → scale-free, so a
volatile name in a merely-relative squeeze passes while its absolute contraction
(and swing-low stop) is wide. Population study confirmed: **85% of fired signals
were hard-capped (median structural stop ~22%); the ratio correlated −0.14 with
the absolute stop distance but +0.67 with the absolute 5-bar range.** The gate was
not enforcing tightness.

Fix: a new gate `terminal_range_pct` = (5-bar high−low)/close ≤ threshold. A
faithful per-signal replay showed a **monotonic** tightness→quality relationship,
and a full-sim threshold sweep confirmed it holds at every threshold and fixes the
worst year (2024). **Adopted at 7%** — run `372eb235`:

| | baseline `481fcc06` | terminal 7% `372eb235` |
|---|---|---|
| Return | +7.78% | +8.26% |
| Win rate | 39.1% | **47.6%** |
| Profit factor | 1.23 | **1.68** |
| Max drawdown | 9.86% | **4.58%** |
| Calmar (ret/DD) | 0.79 | **1.80** |
| Trades | 46 | 21 |

The win is **risk-adjusted** (drawdown halved, Calmar doubled), not raw return.
Config: `signal_engine.terminal_range_max_pct: 7.0`.

---

## 2. WHAT DIDN'T — the dead ends (all validated, all rejected)

### 2a. Loosening the accumulation gate (`down_vol_share_max`)
The near-miss study (below) flagged the accumulation gate as the *only* one whose
rejected setups looked profitable (+0.266R, n=20). A full-sim sweep 0.33→0.37→
0.41→0.45 showed 0.37 lifting return to 10.58% at *identical* PF — **but the entire
gain was one 2025 trade; per-year it made 2023 and 2024 worse.** Failed the
sub-period consistency guard. **Kept at 0.33.** (Textbook overfit catch.)

### 2b. Gate-attribution / near-miss study
For every regime-allowed bar, which gate is the *sole* blocker, and would its
near-misses have been profitable? (This measures the first-order effect of
*dropping* each gate.)

| sole blocking gate | near-misses | exp R if taken |
|---|---|---|
| prior_advance_insufficient | 78 | +0.002 (breakeven) |
| no_volume_dryup | 76 | −0.064 |
| macd_line_not_rising | 52 | **−0.366** |
| telescope_not_contracting | 24 | −0.188 |
| structure_too_wide | 21 | −0.080 |
| distribution_detected (accumulation) | 20 | +0.266 |

Reading: **most gates are load-bearing** — they reject breakeven-to-negative
setups (dropping them imports losers). `macd_line_not_rising` is the single
strongest filter. **`prior_advance` is the biggest blocker but pure breakeven** —
it halves the candidate count and adds zero edge (a candidate to *drop* for
simplicity, but it won't add profit). Conclusion: a soft-AND / scoring scheme
would *import* the trades the hard gates correctly kill.

### 2c. Combinatorial gate on/off sweep — NOT attempted (by design)
11 gates → 2,048 subsets against ~21-54 trades = an overfitting machine. The
disciplined substitute is the large-sample feature study below.

---

## 3. THE DEFINITIVE TEST — large-sample VCP feature importance (OOS)

To go beyond "near-miss" (which only sees setups one gate away from firing), a
global study on the full setup space:

- **Population:** Mark Minervini Trend Template (SMA 50/150/200 stack, SMA200
  up ≥1 month, price ≥30% above 52wk low and within 25% of 52wk high). This is the
  Stage-2 definition, kept minimal so quality features stay *measurable*.
- **Outcome:** reached **+2R before −1R** (our 3-step stop) → win (base rate
  **~30%**); plus **MFE in R** over 40 bars (mean 1.56R) as the magnitude
  co-outcome (proxy for the trailing edge).
- **Sample:** 62,185 candidates (stride-sampled to reduce autocorrelation).
- **Validation:** **by-ticker 50/50 train/test split** (both halves span all
  years → controls regime and prevents same-base leakage). A feature counts only
  if train and test correlations agree in sign and are both meaningful.
- **Features (~47):** all current C gates; VCP re-measured many ways (structure
  short/long pairs, terminal windows 3/5/7/10, telescope ratios, down-vol windows
  + close-vs-open definition, up/down-vol ratio, dry-up variants, ATR-contraction
  20/40/60); bar-sequence (up/down streaks, up-day ratio, NR7, inside-bar,
  range-contraction); candlesticks (doji, bullish engulfing, pin-bar/**kangaroo
  tail**, closing strength, wick fractions, gap); and the **1.5× 20d-avg volume
  breakout** trigger.

### Result 1 — nothing predicts WIN
Every feature's correlation with winning is **≤ 0.035**, train and test barely
agree. No parameterization of VCP tightness/telescope/volume, no bar-sequence, no
candlestick, and **not the 1.5× volume breakout** (win corr −0.008/−0.005)
predicts whether a template setup reaches +2R before −1R. **Win rate is ~30%
regardless of setup quality.**

### Result 2 — MFE magnitude has a real signal, but it's VOLATILITY, not quality
A cluster replicates OOS for the *size* of the run (train / test corr):

| feature | MFE corr (train/test) | direction |
|---|---|---|
| dist_52wk_high | +0.124 / +0.116 | further below high → bigger run |
| base_depth40 | +0.101 / +0.115 | deeper base → bigger run |
| prox_pivot | +0.100 / +0.106 | further below pivot → bigger run |
| prior_advance | +0.096 / +0.112 | bigger prior advance → bigger run |
| term_3/5/7 | +0.06–0.08 | **looser** terminal range → bigger run |
| downvol_10 | +0.080 / +0.075 | **more** down-volume → bigger run |
| streak_up | −0.065 / −0.065 | less extended → bigger run |

These point **opposite to VCP "quality"** (looser, deeper, more-down-volume,
less-extended → bigger runs). It is a **beta / room-to-run effect** — bigger
excursions both ways, *not* higher reliability (win corr ≈ 0). Chasing it means
*more* drawdown — the opposite of what the terminal gate buys.

### Result 3 — candlesticks & volume breakout: null
kangaroo-tail, doji, bullish-engulfing, gap, wick fractions, NR7, inside-bar, and
the 1.5× volume breakout are **all ≤ 0.03 on both outcomes and none replicate.**
Entry-bar shape and the breakout-volume surge carry no signal in the VCP context.

---

## 4. Conclusions

1. **There is no entry-setup-selection edge to find in VCP, systematically.** We
   measured it a dozen ways on 62k samples with out-of-sample validation; win rate
   is flat at ~30% and the only replicating signal (MFE magnitude) is a volatility
   proxy pointing away from quality.
2. **The VCP quality gates are risk control, not edge.** The terminal gate helped
   by cutting drawdown (9.9%→4.6%), not by picking winners. Gates avoid disasters;
   they don't find profit.
3. **The edge is the Template (population) + the trail (captures the fat-tailed
   MFE).** This matches published systematic replications of discretionary
   VCP/CANSLIM: the edge lives in trend-riding + risk management, not setup
   selection.
4. **Candlestick-reversal ideas (kangaroo) belong to a different archetype**
   (rejection/reversal, not continuation) — they showed no signal here and, if
   pursued, should be a separate strategy, not a VCP feature.

**Adopt:** Strategy C at `terminal_range_max_pct: 7.0` (run `372eb235`) as the
best version. Simplifying the neutral gates (`prior_advance`, `macd_below_zero`,
relaxing the EMA chain) is defensible for robustness/cleanliness but will not add
return — only keep gates that demonstrably cut drawdown.

**Where remaining edge could live (not yet explored):** the **exit/trail**
(capturing more of the MFE that already exists), position sizing, or a *deliberate*
higher-beta variant (loosen toward the MFE/volatility signal for bigger swings,
accepting bigger drawdown — a risk-appetite choice, not free alpha).

### Caveats
- Univariate/linear analysis (no interactions), but with all 47 features flat on
  win and only a volatility cluster on MFE, a strong hidden interaction edge is
  unlikely and would overfit. Quintile checks found no hidden monotonic thresholds.
- Outcome proxies the trail via MFE; a very specific trail behavior could differ —
  which only reinforces "the lever is exits."
- Survivorship bias in the pre-2020-thin universe; 5-year window.

### Reproduce
Scripts were session-scratch (ephemeral). Rebuild from this note: population =
Minervini template; outcome = +2R-before-−1R + MFE(R); by-ticker OOS split;
features as listed. The vectorized fast path + `walk_forward/sweep.py` make the
full-universe runs ~1-3 min each. See [[project-strategyc-tuning]] and
[[project-wf-vectorized-fastpath]].

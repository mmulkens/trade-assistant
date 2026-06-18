# Benchmark-MACD Protection — A/B vs Baseline (Strategy C)

**Date:** 2026-06-17
**Strategy:** C (VCP pre-breakout), Strategy-C-only run (`--strategies strategy_c`)
**Universe:** Nasdaq-100 + S&P 500 + Russell 2000 (2,133 tickers)
**Period:** 2025-01-02 → 2026-06-12
**Design doc for the mechanism:** [benchmark_exit_signal.md](benchmark_exit_signal.md)

Both runs use the **identical** bc07fdc1-era configuration (recovered and verified — see
the *Provenance* note at the bottom). The only difference between them is the two
benchmark-MACD switches. The comparison is therefore a clean read on what the MACD
logic does, holding everything else constant. The walk-forward simulator is
deterministic (a re-run reproduces the baseline byte-for-byte), so these deltas are
real, not run-to-run noise.

| Run | `macd_regime_filter` (regime gate) | `macd_protect_enabled` (per-position) |
|---|---|---|
| **Baseline** | off | off |
| **MACD** | on (3/21/3, N=1) | on (3/21/3, N=1) |

---

## Headline

| Metric | Baseline (MACD off) | MACD on | Δ |
|---|---|---|---|
| **Return** | +2.17% | **+38.30%** | **+36.1 pp** |
| **Max drawdown** | 20.19% | **10.29%** | **−9.9 pp (halved)** |
| **Profit factor** | 1.03 | **1.62** | +0.59 |
| **Expectancy** | +0.037R | **+0.294R** | **+0.257R (≈8×)** |
| **Win rate** | 42.4% | 43.0% | +0.6 pp |
| **Avg win** | +1.65R ($2,358) | +1.64R ($2,503) | flat |
| **Avg loss** | −1.15R (−$1,688) | **−0.73R (−$1,167)** | **+0.42R / −31%** |
| **Avg hold** | 42.7 days | 31.7 days | −11 days |
| Entries | 93 | 101 | +8 |
| Closed | 85 | 93 | +8 |
| Open at end | 8 | 8 | — |

The win rate barely moved (42.4% → 43.0%) and the average winner is unchanged (~+1.65R).
**The entire improvement comes from the loss side and from drawdown control** — exactly
what a protection overlay should do. Expectancy rose almost entirely because the average
loss shrank from −1.15R to −0.73R.

---

## Exit breakdown

### Baseline (MACD off)

| Exit reason | n | P&L | Avg R |
|---|---|---|---|
| 🏃 trail_stop | 36 | +$84,903 | +1.65R |
| 🛑 stop_hit | 48 | −$81,444 | −1.16R |
| ⏳ time_exit | 1 | −$1,288 | −0.84R |

Losses are dominated by **48 full stop-hits at −1.16R each**. The strategy is a coin-flip
(42% win) with a thin positive expectancy — the +2.17% is barely above break-even.

### MACD on

| Exit reason | n | P&L | Avg R |
|---|---|---|---|
| 🏃 trail_stop | 42 | +$100,133 | +1.57R |
| 🛡️ **macd_exit** | 25 | −$13,491 | **−0.37R** |
| 🛑 stop_hit | 25 | −$47,015 | −1.13R |
| ⏳ time_exit | 1 | −$1,324 | −0.84R |

Full stop-hits **halved (48 → 25)**. In their place, **25 `macd_exit` trades close
underwater positions early at −0.37R** instead of letting them bleed to a full −1.13R stop.
That is a ~68% reduction in loss severity on the positions the protection caught.

---

## What drives the +36 pp — two distinct effects

The combined run mixes two mechanisms. They contribute differently, and it is important
to be honest about which is robust.

### 1. Per-position protection (robust, by design)

- **25 `macd_exit` trades, all losses, −$13,491 total (avg −$540 / −0.37R).**
- Had these been held to their stops they would have averaged ~−1.13R (the run's stop-hit
  average) — roughly −$1,450 each. Cutting them early saved on the order of **$14k of
  losses** and is the direct cause of:
  - **Max drawdown halving** (20.2% → 10.3%)
  - **Avg loss −1.15R → −0.73R**
  - **Profit factor 1.03 → 1.62**
- This effect does **not** depend on which trades entered — it acts on whatever is open
  when the benchmark turns red. It is the repeatable, designed win.

The winning side also shows the **stop-ratchet** working: `trail_stop` count rose 36 → 42
and winners were not cut short (avg win held at ~+1.64R). Positions in profit when the
market turned red had their stops tightened toward break-even rather than being closed,
so they stayed in the trades that kept running.

### 2. Entry reshuffling via the regime gate (the fragile part)

- The regime gate halted new entries on **117 of 362 scan days (32%)** — N=1 makes it
  aggressive (any single red day blocks entries).
- This changed the entry set substantially: only **67 of 93** baseline entries survive in
  the MACD run. The reshuffle **re-captured ARCB (+$7.8k)**, a winner the baseline had
  missed (though SPHR and NEM stayed missed).
- This is the **same gate-boundary sensitivity** documented in the +40%/+2% provenance
  investigation: small changes in run-time state reshuffle knife-edge entries. Here it
  happened to land in our favour. It inflates the return number and should **not** be
  counted as a reliable, repeatable effect.

> **Bottom line on attribution:** the **drawdown halving (20% → 10%) is the solid,
> attributable win** of the per-position protection. The jump to +38% return is amplified
> by entry-set luck from the regime gate and should be read with caution. A clean
> attribution needs two isolation runs (protect-only and regime-only) — see *Next steps*.

---

## Regime gate activity

| | Value |
|---|---|
| Total scan days | 362 |
| Red days (new entries halted) | 117 (32%) |
| Confirmation | N=1 (acts on the first red day, no smoothing) |

A third of all days blocked new entries. With N=1 this is the most aggressive setting;
raising `macd_regime_confirm_days` would reduce the share of blocked days and shrink the
entry-reshuffle effect, isolating more of the (robust) protection benefit.

---

## Next steps

1. **Isolation runs** to attribute the effect cleanly:
   - *Protect-only* (`macd_regime_filter: off`, `macd_protect_enabled: on`) — pure drawdown
     protection without changing which trades enter. **This is the key test** for the
     repeatable benefit.
   - *Regime-only* (`macd_regime_filter: on`, `macd_protect_enabled: off`) — pure entry-gating.
2. **Confirmation-window sweep** (N = 1, 3, 5) on the regime gate to see how much of the
   return gain is entry-reshuffle noise vs. genuine bear-day avoidance.
3. Re-test on a baseline whose entries are stable (the boundary fragility makes the
   absolute return jumpy regardless of MACD).

---

## Provenance note (why the baseline is +2.17%, not +40.15%)

The historical bc07fdc1 run reported **+40.15%**. That result could not be reproduced on
the current code: with the **identical** configuration (verified against the June-14
config file and recovered from the June-13 run log — the `strategy_c_2026-06-13.md` Run-1
table mis-records the dry-up gate as 5/50/0.85; the real values are **4/20/0.70**), the
current code returns **+2.17%**.

The discrepancy was traced exhaustively and is **not** caused by config, data, indicator
formula, engine gate logic, the shared-driver refactor, look-ahead, or non-determinism —
all were verified identical/clean (the indicator values for shared trades are bit-identical
across runs, and a re-run reproduces +2.17% exactly). The +40% hinged on ~18 **gate-boundary
entries** (e.g. DXPE at dry-up 0.6906 vs the 0.70 threshold) that captured the big winners
(~$39k of the $40k); a small change in run-time state flips them and the result collapses.
bc07fdc1 evidently ran on a transient working-tree/cache state that is no longer recoverable
from git or disk.

**Implication:** the +2.17% baseline is the honest, deterministic, look-ahead-free result
of the current code. The MACD deltas above are measured against it. The strategy's headline
+40% was fragile/overfit to boundary conditions, which is an independent reason to value a
protection overlay that reduces tail risk.

---

## Run IDs

| Run | run_id |
|---|---|
| Baseline (MACD off) | `441f74af-89d8-4228-83ed-29bf7d4aaccd` |
| Baseline re-run (determinism check, identical) | `08fd0b9d-c290-435c-8cae-1b52caafcd9e` |
| MACD on (regime + protect, 3/21/3, N=1) | `e1af4de3-e461-438f-8bef-51efafcd1abd` |
| Historical (irreproducible +40.15%) | `bc07fdc1-85ed-4963-befb-d3d3b7df6167` |

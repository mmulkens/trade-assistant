# stats_framework — statistical validation of trading strategies

The four-step development process (in-sample excellence → in-sample permutation →
walk-forward → walk-forward permutation) built on Timothy Masters' permutation
methodology.

The Dutch theory note `sandbox/statistisch_toetsingsraamwerk_NL.md` explains **why**
each piece exists. This document covers **how** it is implemented, and — more
importantly — **what the calibration runs revealed**, including two design
corrections that only surfaced once the thing was running.

---

## Why it exists

Three studies in a row produced results that looked like edge and were not:

| study | looked like | actually was |
|---|---|---|
| momentum | +38.6% excess | survivorship (PIT reconstruction: −2.7%) |
| Marubozu bracket | +0.49%/trade | 11 days of market drift |
| Strategy C (VCP) | positive expectancy | no separation between winners and losers |

Each time the diagnosis needed a bespoke control built by hand. This package makes
the honest test the *default* path, so the next idea costs ~20 lines to evaluate
properly instead of a week of ad-hoc null construction.

## The two tiers

The load-bearing design decision. Step 2 costs `n_perm × n_configs × one_backtest`;
at 200 × 36 that is 7,200 backtests, and step 4 multiplies again by the fold count.

- **Tier 1 — this package.** Vectorised `simulate() → return stream → metric`. No
  position manager, no risk layer, no database, no logging. ~1 ms per backtest.
- **Tier 2 — `walk_forward/`.** Anything surviving all four gates is run *once*
  through `WalkForwardRunner` with real position management, costs and capital
  limits.

Tier 1 answers *is there signal*; Tier 2 answers *can we harvest it*. Dragging the
existing runner into a 100k-iteration loop was never viable.

---

## Modules

| file | role |
|---|---|
| `permute.py` | bar permutation, single frame or synchronised panel |
| `spec.py` | the `Strategy` contract plus `from_positions` / `bracket` helpers |
| `metrics.py` | profit factor, Sharpe, the optimiser objective |
| `steps.py` | the four steps and the `optimize()` atom they share |
| `report.py` | verdict table |
| `registry.py` | append-only log of every family tested (multiple-testing tally) |
| `strategies/` | pluggable definitions; two are calibration controls |

### permute.py

Decomposes each bar into log components (`gap`, `high-reach`, `low-reach`, `body`),
shuffles them, rebuilds cumulatively from the last real close. Two modes:

- **`component`** (default, Masters) — gaps and the intrabar triplet get
  independent permutations. Destroys the most structure. Side effect: a synthetic
  bar mixes one source bar's gap with another's body, so the daily-return
  distribution and cross-sectional correlations survive only approximately.
- **`bar`** — the whole bar moves as a unit; pure exchangeability of intact bars.
  Return multiset and correlation matrix preserved essentially exactly.
  **Prefer this for panel work.**

Both modes were verified on build (2026-08-07): drift preserved to 0.00e+00, all
bars internally valid, warmup untouched, every component multiset preserved to
~1e-15, and volatility-clustering autocorrelation collapsing from +0.361 to ~0.02.
Panel mode keeps `corr(AAPL, MSFT)` at 0.615 → 0.615 in `bar` mode versus 0.615 → 0.587 in
`component`; independent per-name shuffles drop it to +0.02, which is the error the
shared shuffle exists to prevent.

**Exact drift preservation is the property that matters most.** Total log return is
`sum(gap) + sum(body)`, both permuted multisets, so the synthetic series ends on the
same price. A strategy that merely holds long therefore scores identically on
synthetic data and lands at p ≈ 0.5 automatically — no hand-built buy-and-hold
control needed.

### spec.py — the strategy contract

> Everything that determines P&L must live inside the function that receives the data.

Signal rule, order type, fill logic, stop, target, timeout and sizing all go inside
`simulate()`. The grid, the metric, the train/test boundary and the cost model stay
outside and identical across real and permuted runs.

`simulate()` returns a **return stream**, not signals, because a bracket strategy
exits intraday at the stop price and a daily position series cannot express that.
The stream may be per-bar or per-trade: a strategy is only ever scored against
permuted versions of *itself*, so the convention need only be internally
consistent. **Never compare raw scores across strategies — compare p-values.**

Fill rules may never hand you a better price than the bar offered; a buy-stop gapped
through fills at the open. Same-bar stop/target ties resolve to the stop.

---

## Two design corrections the calibration forced

### 1. Profit factor is blind to sizing edges

PF is invariant to scaling the return stream. Volatility management multiplies
returns by a *time-varying* factor, and PF barely moves. Run against the volscale
control, PF selected the **least**-scaled configuration (exposure 0.99 — plain
buy-and-hold) and returned p = 0.60.

The objective is therefore now declared **per strategy**: `pf` for discrete-trade
strategies where each trade is a win or a loss, `sharpe` for continuous exposure.
This is safe precisely because scores are never compared across strategies.

### 2. A permutation test cannot detect look-ahead bias

The obvious positive control — a strategy that peeks at tomorrow's return — does
not work. A cheating rule exploits the synthetic series exactly as well as the real
one (it peeks at whatever bar now sits next), scores just as high under the null,
and lands at p ≈ 0.5.

Permutation tests ask whether the *ordering* of bars carries information exploitable
by **backward-looking** rules. Look-ahead must be caught by code review, not
statistics. Hence `from_positions()` applies the one-bar shift centrally, so no
strategy can get it wrong individually.

---

## Calibration — what the instrument can actually see

### Detection power (measured on build, 2026-08-07)

Synthetic series with a hidden two-state drift regime (regime-switching drift, mean
duration 60 bars, daily vol 1.1%); `strength` is the regime drift as a multiple of
daily volatility. 2,015 bars, 15-config grid, 100 permutations, TrendFilter, three
seeds per level.

| strength | real Sharpe | null mean | median p | seeds significant |
|---|---|---|---|---|
| 0.00 | 0.242 | 0.291 | 0.426 | 0/3 |
| 0.05 | 0.366 | 0.354 | 0.356 | 0/3 |
| 0.10 | 0.630 | 0.442 | 0.099 | 1/3 |
| 0.20 | 1.657 | 0.682 | 0.010 | **3/3** |
| 0.40 | 3.250 | 1.210 | 0.010 | **3/3** |

**The machinery is sound in both directions:** it manufactures nothing at strength
0.00, and detects injected structure reliably from strength 0.20. The detection
threshold sits near strength 0.15–0.20, which on this sample size corresponds to an
in-sample Sharpe around 1.5.

That is a demanding bar, and it is the single most useful number here: on one asset
over eight years with a modest grid, **subtle effects are simply not provable**.
More data (a panel) is the lever that lowers it.

### Real-market runs

| strategy | role | stat | null mean | p | outcome |
|---|---|---|---|---|---|
| `volscale` | positive control | Sharpe 0.911 | 0.897 | 0.348 | fails |
| `marubozu` | negative control | PF 4.122 | 2.610 | 0.080 | fails (correct) |
| `trend` | real candidate | Sharpe 0.702 | 0.718 | 0.527 | fails |

**`marubozu` is the most instructive line in this document.** Its in-sample profit
factor is **4.12** — a number that looks like a finished product. The permutation
test shows a 36-config search produces PF 2.61 on *noise* routinely, and 4.12 arises
8% of the time by chance. Independent deep study already established this pattern
has no edge, so the framework called it correctly on a result that would otherwise
have been extremely tempting.

**`volscale` did not pass, and that is a real result rather than a bug.** Vol
scaling does lift Sharpe from 0.777 (buy-and-hold) to 0.911. But selection over 16
configurations alone lifts the *permuted* null to 0.897 — so almost the entire
apparent improvement is data-mining bias. The effect is real and too small to prove
on this sample.

**`trend` scored *below* its own null** (0.702 vs 0.718), consistent with the
2026-07 benchmark study finding that the 200d filter underperformed buy-and-hold on
both return and return/drawdown.

### The trade-count diagnostic

`step2` reports real versus permuted trade counts, because permutation also destroys
volatility clustering and stop-based strategies are sensitive to that. Large
divergence means the two worlds are not cleanly comparable:

- `marubozu` 39 vs 50 — mild
- `trend` 72 vs 37 — **large**; real data crosses a moving average far more often
  than permuted data does, so that p-value deserves extra scepticism

---

## Usage

```
python -m stats_framework run <strategy> [--ticker ^GSPC] [--perms 200]
                                         [--mode component|bar] [--split 2021-01-01]
                                         [--train 1000] [--step 125] [--skip-wf]
python -m stats_framework list           # the registry
```

Steps 1–2 run on the in-sample slice; steps 3–4 roll their own windows across the
full series so the optimiser never touches the OOS region directly. `--skip-wf`
stops after step 2, which is where most families die anyway.

## Adding a strategy

```python
class MyIdea(Strategy):
    name = "myidea"
    warmup = 250
    min_trades = 30          # fixed BEFORE looking at any result
    objective = "sharpe"     # or "pf" for discrete trades
    param_space = {"lookback": [20, 50, 100], "threshold": [1.0, 1.5]}

    def simulate(self, data, lookback, threshold):
        ...
        return from_positions(data, pos)     # or bracket(...)
```

Register it in `strategies/__init__.py`. That is the whole cost of an honest test.

---

## The discipline rule

`registry.py` is append-only and every verdict prints the number of families already
tried. **Failing step 2 kills the family — no tweaking and retesting.** Retesting
after seeing the outcome is exactly the selection bias the framework measures, and
it never shows up in the p-value.

Calibration strategies (`volscale`, `marubozu`) are excluded from the tally: they
test the instrument, not the market.

## What this does not fix

- **Survivorship bias** — permutation is blind to it; that lives in the ticker
  selection, not the bar ordering. Only the point-in-time work in `sandbox/` helps.
- **Look-ahead** — see above; code review only.
- **Costs, spread, tax, cash yield** — Tier 2's job. Tier 1 uses rf = 0 deliberately,
  since a constant shifts real and permuted sides equally.
- **Regime change** — step 3 catches some; a strategy can still pass and be an
  artefact of one era.
- **Low power on small samples** — the measured threshold (~Sharpe 1.5 in-sample on
  one asset over 8 years) is a hard constraint, not a tuning issue.

## Next

The panel path (`permute()` already handles lists and dicts with a shared shuffle)
is the main lever for power. Use `mode="bar"` there so the correlation structure
stays exact.

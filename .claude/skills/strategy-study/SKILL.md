---
name: strategy-study
description: Take a trading strategy idea from a rough sentence to a verdict, through Masters' four-step validation in stats_framework/. Use whenever the user proposes, sketches, or wants to test a trading idea, pattern, indicator or entry/exit rule — including ideas from a video, paper or forum. Runs as a paced study with mandatory stop-and-report checkpoints.
---

# Strategy study

Five phases. Each ends with a report and a stop.

## Pacing

The unstructured version of this work moves faster than the findings can be
followed. That is the failure to prevent, ahead of any statistical concern.

1. **One phase per message.** Never report two together, never run ahead.
2. **Hard stops.** An explicit go is required. Absence of objection is not a go.
3. **Lead with the one number that decides the phase**, then at most three
   supporting numbers. Detail goes into a file.
4. **End every checkpoint with:** what this means · what I'd do next · what it costs
   in wall-clock time.
5. **Announce anything over ~2 minutes before starting it** and run it in the
   background.

## Explaining the statistics

Write for someone who follows the reasoning but is not a statistician. The
statistics are the substance here, so they get explained rather than asserted.

1. **Say what a number is the probability of.** "p = 0.33" alone is not a finding.
   "A search like ours produces a result this good on shuffled data one time in
   three" is. Say what it is *not*, when that is the likely misreading — a p-value is
   not the chance the strategy works.
2. **Prefer a measurement to a formula.** If the claim is that profit factor is noisy
   at 50 trades, bootstrap it from real trades with the edge removed and show the
   table. A demonstration on our own data settles what an assertion cannot.
3. **Gloss the jargon on first use** each session: null distribution, effective
   sample size, out-of-fold, purging, scale-invariance, look-ahead.
4. **State the threshold and which side of it we are on**, whenever a number decides
   something.
5. **Separate "this failed" from "this is unmeasurable."** They call for completely
   different next moves — one kills the idea, the other means the test was the wrong
   instrument.
6. **Flag when a number cannot be read at face value** — mismatched signal
   frequencies, a metric blind to what the strategy actually does, a sample dominated
   by one month. A caveated number reported without its caveat is worse than none.
7. **No false precision.** Do not carry four decimals on something that moves in the
   first.
8. **Repeat questions are legitimate.** "Why did we do X again?" gets a full answer,
   not a pointer back.

---

## Phase 1 — Brainstorm and specification

Work through the questionnaire below. A Q&A, not a monologue: propose a default for
each so the user corrects rather than composes. Everything answered here is frozen at
the end of the phase.

### The questionnaire

**The idea**
1. **The economic claim, in one sentence.** Who is on the other side and why do they
   keep losing? A rule without a claim is a pattern search and the framework will
   price it as one.
2. **Where does it come from, and does that setting match ours?** A rule built for
   hourly bars on one instrument may behave completely differently on daily bars
   across a cross-section. Name the mismatch now.

**Scope**
3. **Single or multi instrument?** Single: permutation is one series, but the
   measured detection threshold is an in-sample Sharpe of ~1.5 over 8 years, so
   subtle effects are unprovable. Multi (`--universe N`, `mode="bar"`): one shared
   shuffle preserves cross-sectional correlation, trade counts multiply, and the
   objective becomes a portfolio stream — but name selection introduces survivorship
   unless it is point-in-time.
4. **Which instruments, chosen how?**
5. **Which years to train on, and what is held out?** Default 2013-2019 in-sample,
   2020 onward held out. Note the cost: 2013-2019 is one long bull market, so a
   strategy validated only there may be a regime artefact, and excluding a crash
   means it is unvalidated for crashes. More years buys power and shrinks the OOS.
6. **Bar timeframe.**

**Mechanics**
7. **Entry** — condition, which bar, at what price it is genuinely tradeable.
8. **Exit** — fixed horizon, bracket, or state-based.
9. **Long only or long/short.**

**Statistics**
10. **Which null hypothesis?** The decision most easily got wrong.
11. **Objective** — `pf` or `sharpe`.
12. **`min_trades`**, as a rate per 250 bars.
13. **Grid** — which parameters are tunable, over which ranges, at what resolution.

**Optional layer**
14. **Meta-labeling?** Settle it now, not later.

Notes on the non-obvious answers follow.

### Note on Q10 — which null hypothesis?
The central design decision, and the one most easily got wrong. Ask: *what would have
to be true for this strategy to be worthless, and which randomisation expresses
exactly that?*

Default is bar permutation (`permute.py`), which preserves each bar's own geometry
and each ticker's whole multiset of bars — so total drift, unconditional volatility
and the sum of any per-bar quantity survive exactly. It destroys only relationships
**between bars at different times**. Modes: `component` (gaps and the intrabar
triplet shuffled independently, destroys most structure) or `bar` (whole bar moves as
a unit, exact return multiset and correlation — prefer for panels).

The shortcut test: **would this strategy's P&L change at all if the bars were
shuffled?** If it depends only on quantities permutation preserves, bar permutation
answers nothing and a different null is needed:

| edge lives in | bar permutation | alternative null |
|---|---|---|
| temporal ordering (momentum, reversal, vol timing, seasonality) | correct | — |
| an unconditional cross-sectional characteristic | says nothing | cross-sectional shuffle within date strata |
| the tail of a rolling statistic (compression, dry-up) | distorted — fires far less often in the null | shuffle the indicator tuple within date × ambient-vol strata |
| look-ahead | cannot detect it | code review only |

### Note on Q7-Q11 — constraints that decide the answers
- A fill rule may never hand you a better price than the bar offered; a condition
  settled by a bar's own close is not tradeable on that close.
- Stops interact with the volatility clustering permutation destroys; a fixed horizon
  does not. Prefer a fixed horizon unless the stop *is* the hypothesis.
- A long/short equity rule inherits a structural headwind on the short leg in a bull
  sample.
- `pf` suits discrete trades that are each a win or a loss; `sharpe` suits a
  continuous exposure stream. PF is scale-invariant and blind to sizing edges.

### Note on Q12-Q13 — `min_trades` and the grid
`min_trades` stops the maximisation crowning a 3-trade cell with PF 8. It is only
valid if applied identically to real and permuted runs, and fixed before any result.

**It takes two numbers, and both must hold** — the standard here is **100 absolute
and 25 per year**, which cannot be satisfied by less than four years of history.
`Strategy.trade_floor()` returns the binding one for whatever window is being
optimised.

- The **absolute** part guards a single cell's reliability. Bootstrapping a real
  trade population with its mean removed (true edge zero): at 50 trades 16% of cells
  still reach PF 1.5 and 4.7% reach 2.0; at 100 that falls to 7.9% and 0.9%. Lowering
  the floor does not lower the bar — the null is the max over the grid, so admitting
  thinner cells *raises* what the real result must beat.
- The **rate** part keeps the floor meaning the same thing on a 7-year in-sample
  slice and a 1000-bar walk-forward window. An absolute-only floor silently becomes a
  harsher filter inside the walk-forward, and folds qualifying nothing are skipped.

Trade count is a poor measure of evidence either way: `n_eff_months` is what catches
a large count bunched into one turbulent stretch. And note the floor matters less
than the **cell count** — that is the dominant lever on how high the null sits.

The step-2 null is the **maximum over the grid** on shuffled data, won by whichever
cell sits nearest the floor, where the metric is noisiest. **The height of the null is
set by how many noisy cells the search admits, not by how good the idea is.**

- Cut **dimensions**, not resolution — neighbouring cells are correlated and the
  permutation prices that, so finer steps on an existing axis are nearly free.
- Prefer a per-bar exposure stream on Sharpe over discrete trades on PF where the
  strategy allows it: thousands of observations per cell, no lottery.
- Target tens of cells, not thousands.

### Note on Q14 — meta-labeling
The primary strategy decides the **side**; a secondary classifier decides **whether
to take the bet**. It raises win rate and profit factor by *skipping* trades, not by
finding new ones. Raise it as an option and settle it now, not later.

If included, four constraints are not negotiable:
- **The model is fitted inside every permutation.** Per permutation: re-run the
  primary optimisation → take *its* winner → fit on *that* winner's trades. One fit
  per permutation. A model fitted once on real data voids the p-value.
- **Out-of-fold predictions, purged and embargoed.** A trade spanning `[t, t+h]`
  overlaps its neighbours, so naive K-fold leaks outcomes into training.
- **Capacity widens the null** — a forest is an enormous grid. Pre-register the
  feature list, keep the model small. Features permutation *preserves* add capacity
  without signal.
- **Filtering cuts trade count**, so set `min_trades` on the post-filter count.

Expect meta-labeling to raise the in-sample number and not the p-value, unless the
underlying edge is real.

### Output
Write the spec to `stats_framework/results/<strategy>/PREREG.md`: null and mode,
grid, objective, floors, exit rule, universe, dates, and any meta-model's features
and capacity. **After this, changing the design starts a new study.**

STOP.

---

## Phase 2 — Step 1 (in-sample excellence) + frequency check

```
python -m stats_framework run <name> --universe 500 --mode bar \
    --start 2013-01-01 --split 2020-01-01 --step1-only
```

Floors: `pf` 1.0, `sharpe` 0.3.

Report together:
- best cell, its trade count, and the **concentration diagnostic** — trade count is a
  poor measure of evidence, `n_eff_months` is the real one
- the honest baseline: what did the same bars pay anyway?
- **frequency check** on one permuted panel: entry-count ratio *and* time-in-market
  ratio. Phase 1b decided in principle; this measures whether the design achieved it.
  Population size off by more than ~20% means step 2's p-value will not be readable —
  say so now rather than after. A matched exposure with divergent turnover is fine.

Most families should die here, and dying here costs no permutations.

STOP.

---

## Phase 3 — Step 2 (in-sample permutation)

Drop `--step1-only`, keep `--skip-wf`. 200 permutations to screen, 1000 to confirm.
Report the statistic, the null mean, p, and real-vs-permuted trade counts.

**Failing step 2 kills the family. No tweaking, no retesting, no inverting.**
`registry.py` is append-only and prints how many families have been tried, because a
p-value must be read against the real number of attempts.

STOP.

---

## Phase 4 — Steps 3 and 4 (walk-forward, WF permutation)

Survivors only. Drop `--skip-wf`. Then Tier 2: one run through
`walk_forward/WalkForwardRunner` with real position management, costs and capital
limits. Tier 1 answers *is there signal*; Tier 2 answers *can we harvest it*.

STOP.

---

## Phase 5 — Verdict and write-up

Record the outcome in `stats_framework/stats_framework.md` and in memory, including
what the failure *taught*, not just that it failed.

---

## Standing rules

- **Diagnostics are allowed; tweaks are not.** Explaining a result is legitimate.
  Changing the design after seeing it is snooping. A diagnostic that touches
  parameters reports the **whole surface**, never the best cell, labelled as
  robustness.
- **Never invert a strategy after seeing it lose.** It needs pre-registration on
  other data.
- **Dropping a parameter region on sample size is legitimate; on results is not.**
- **Report faithfully whichever way it lands**, with the number.
- **Permutation cannot detect look-ahead or survivorship.** Code review and
  point-in-time data respectively.

## Running a phase in a subagent

The `strategy-phase` agent executes one phase and returns its checkpoint report. Use
it when a phase involves heavy data loading, long runs or noisy script output that
does not belong in the main conversation — it absorbs that and returns only the
numbers.

One phase per invocation, always. A subagent cannot stop and wait for a decision, so
handing it a whole study would silently remove every checkpoint. The stops, and the
decisions they exist for, stay in the main conversation. Its report is not shown to
the user directly — relay what matters.

## Where things are

| | |
|---|---|
| framework | `stats_framework/` — `permute.py`, `spec.py`, `metrics.py`, `steps.py` |
| how-to and calibration | `stats_framework/stats_framework.md` |
| theory, in Dutch | `sandbox/statistisch_toetsingsraamwerk_NL.md` |
| strategies | `stats_framework/strategies/` — `volscale` and `marubozu` are calibration controls, keep |
| results per run | `stats_framework/results/<strategy>/<timestamp>/` |
| the tally | `stats_framework/registry.jsonl` |

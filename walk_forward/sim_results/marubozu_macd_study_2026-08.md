# MACD-Trough + Bullish-Marubozu Reversal Pattern — 2026-08

Context: after the VCP (`vcp_refinement_study_2026-07.md`) and momentum
(`benchmark_momentum_study_2026-07.md`) tracks both came back with no findable
stock-*selection* edge, this note tests a change of direction — a **single, concrete
candlestick/indicator pattern** applied to a short watchlist of highly liquid names, or
to the index itself, rather than a ranking system over hundreds of stocks.

**Bottom line: the pattern has no edge.** Over 13.6 years and 1,992 firings on the 200
most liquid US names, the forward return after the pattern is statistically
indistinguishable from entering on a random day (permutation p = 0.30-0.80 at every
horizon from 1 to 20 days), and slightly *below* the all-bars baseline at 5, 10 and 20
days. The reason is specific and diagnosable: **conditions 1-2 and condition 3 pull in
opposite directions.** The below-zero MACD is a mild dip-buying positive; the bullish
Marubozu requirement is a measurable negative that cancels it out.

Script: `sandbox/marubozu_macd.py` (run from repo root). Saved output:
`sandbox/out/marubozu_top200.txt`, `marubozu_top15.txt`, `marubozu_gspc.txt`; per-event
dump `sandbox/out/marubozu_events.csv`.

---

## The pattern as specified

All three evaluated on the signal bar `t`, all known at that bar's close:

| # | condition | meaning |
|---|---|---|
| 1 | `macd_line[t] < 0` | we are inside a down-leg, buying a pullback |
| 2 | `hist[t] < 0` and `hist[t] > hist[t-1]` | still red, but *lighter* than yesterday |
| 3 | `close > open` and `(close-open) >= 0.9 x (high-low)` | bullish Marubozu |

MACD is 12/26/9 on the close, taken from `signal_engine.indicators.macd` so the maths is
identical to the rest of the system. Entry is the **next bar's open** (the signal only
completes at t's close, so t's close is not tradeable by a rules-only system); exit is the
close `h` bars after the signal bar.

## Method — what the numbers are measured against

A raw hit rate on a long-only pattern is meaningless: stocks drift up, so *any* long entry
wins slightly more than half the time. Every figure is therefore reported against two nulls:

- **All-bars baseline** — the same entry/exit rule fired on *every* bar of the same names
  over the same window. "What did not being clever get you."
- **Common-shift permutation** — the entire event mask is circularly shifted in time by the
  same offset for every ticker. This preserves the number of events per name *and* their
  cross-sectional clustering (a market-wide down day fires many names at once), breaking
  only the link between the signal and the dates it landed on. Evaluated exactly at all
  3,406 offsets via FFT cross-correlation rather than by sampling. A naive per-name random
  draw would badly understate the variance precisely because of that clustering.

Universe: the 200 highest median-dollar-volume names in the cache with ≥95% coverage of
2013-01-02 → 2026-07-20 (3,406 bars); also run on the top 15 alone and on `^GSPC`.
Survivorship note: the universe is "liquid *today*, tested back to 2013", but since the
study compares pattern-days against all-days *for the same names*, the bias applies to
both sides and largely cancels in the edge measure.

---

## Result 1 — the pattern itself: nothing

200 names, 1,992 events on 890 distinct dates (0.29% of all bars).

| horizon | pattern mean | baseline mean | edge | win rate | perm p |
|---|---|---|---|---|---|
| h=1  | 0.12% | 0.03% | **+0.09pp** | 52.9% | 0.052 |
| h=3  | 0.24% | 0.17% | +0.07pp | 54.1% | 0.298 |
| h=5  | 0.19% | 0.32% | −0.13pp | 53.9% | 0.804 |
| h=10 | 0.54% | 0.67% | −0.13pp | 57.0% | 0.750 |
| h=20 | 1.45% | 1.39% | +0.06pp | 57.4% | 0.481 |

The only sub-0.10 p-value is h=1, which is one marginal result out of five horizons tested
— exactly what chance produces — and +0.09pp on a one-day hold does not survive spread and
commission. On the 15-name watchlist (149 events) every horizon is flat to negative with
p = 0.42-0.78. On `^GSPC` alone (body threshold relaxed to 0.6, since a 0.9 Marubozu is
almost nonexistent on an index; 136 events) the pattern returns 0.13% at h=5 against a
0.24% baseline.

**Per-name reliability is nil:** 95 of 200 names (48%) beat their own baseline — a coin
flip — with a median excess of −0.13pp. Individual names look dramatic (WYNN +3.98%,
FCX −4.49% at h=5) purely because each has only 5-19 events.

## Result 2 — *why*: the three conditions fight each other

Ablating the gates (mean forward return, 200 names):

| gates held | n | h=5 | h=10 |
|---|---|---|---|
| 1. MACD line < 0 | 266,708 | **0.44%** | **0.93%** |
| 2. hist red & rising | 156,202 | 0.31% | 0.66% |
| 3. bullish Marubozu | 11,641 | 0.18% | 0.46% |
| 1+2 | 93,195 | 0.42% | 0.83% |
| 2+3 | 4,020 | 0.04% | 0.28% |
| **1+2+3 (the pattern)** | 1,992 | 0.19% | 0.54% |
| all bars (baseline) | 680,977 | 0.32% | 0.67% |

Condition 1 alone is *above* baseline (0.44 vs 0.32 at h=5) — a small, ordinary
dip-buying effect. Condition 3 alone is *below* it (0.18 vs 0.32). Adding the Marubozu to
1+2 takes 0.42% down to 0.19%.

Holding gates 1+2 fixed and sorting every qualifying bar by candle strength makes the
mechanism explicit:

| signal-bar body `(close-open)/(high-low)` | n | h=5 | h=10 |
|---|---|---|---|
| ≤ −0.5 (bearish Marubozu) | 10,315 | **0.66%** | **0.97%** |
| −0.5 … −0.1 (down bar) | 18,022 | 0.47% | 0.86% |
| −0.1 … 0.1 (doji) | 10,410 | 0.46% | 0.89% |
| 0.1 … 0.5 (mild up) | 26,330 | 0.40% | 0.87% |
| 0.5 … 0.9 (strong up) | 26,124 | 0.33% | 0.72% |
| ≥ 0.9 (bullish Marubozu) | 1,992 | 0.19% | 0.54% |
| all bars | 680,977 | 0.32% | 0.67% |

Monotone, top to bottom, across 93k observations: **the stronger the signal-day candle,
the worse the forward return.** The Marubozu is not a neutral confirmation filter — it is
the single worst bucket on the ladder. This is short-term reversal, the same effect that
made "top-1 of the week" momentum catastrophic in the previous study: by the time a stock
closes on its high after a wide-range day, the bounce being bought has already happened.

**Entry timing is not the problem.** Entering at the signal bar's close instead of the next
open makes it *worse* (0.06% vs 0.12% at h=1) — the overnight gap after a bullish Marubozu
averages −0.06%, so the open is if anything a slightly better fill, and no hidden edge is
being given away between the close and the open.

## Result 3 — the inverted version is *not* a finding (regime-dependent)

The obvious next thought — invert condition 3, buy the MACD trough on a *weak* candle —
does not survive a time split. Splitting the window at 2019-10-08:

| body bucket | h=5 first half | h=5 second half | h=10 first | h=10 second |
|---|---|---|---|---|
| ≤ −0.5 (bearish) | 0.45% | **0.86%** | 0.72% | **1.20%** |
| −0.5 … −0.1 | 0.50% | 0.44% | 0.91% | 0.82% |
| −0.1 … 0.1 | 0.56% | 0.37% | 1.02% | 0.77% |
| 0.1 … 0.5 | 0.52% | 0.28% | 1.00% | 0.74% |
| 0.5 … 0.9 | 0.54% | 0.14% | 1.11% | 0.36% |
| ≥ 0.9 (bullish) | 0.36% | 0.04% | 0.90% | 0.21% |
| baseline | 0.32% | 0.32% | 0.68% | 0.67% |

The entire monotone ladder lives in **2020-2026**. In 2013-2019 it is flat, and at h=10 it
is mildly *inverted* — the bullish Marubozu bucket beat baseline (0.90 vs 0.68). So the
honest reading is not "invert the pattern and it works": it is that the reversal gradient
is a property of the post-2020 volatility regime, and the pattern's own sign flips between
halves (h=10: +0.22pp first half, −0.46pp second). An effect whose sign depends on which
half you look at is not tradeable.

## Excursions, for the record

Over a 20-bar hold from entry: mean MFE +7.2%, mean MAE −6.4%, and the signal bar's low
sits 3.2% below the entry price on average. A stop placed under the Marubozu's low would
have been hit in **63.4%** of cases within 20 bars — the "tight stop under the signal
candle" that makes this pattern attractive on a chart is, in practice, hit about two times
in three before the horizon plays out.

---

## Conclusion

The pattern as specified is not an edge; it is two mild positives and one measurable
negative that net to zero. The negative is condition 3, and it is negative for a
well-documented reason (short-term reversal), not by accident — which means loosening the
0.9 body threshold does not rescue it (the sweep from 0.5 to 0.95 stays at or below the
baseline throughout).

Three transferable lessons, consistent with the previous two studies:

1. **Confirmation candles are entry-timing taxes.** Waiting for the strong close means
   buying after the move. Every filter that demands visible strength on the entry bar has
   now cost us return in this data.
2. **Short-term reversal is the dominant micro-structure effect in this universe** — it
   sank "top-1 of the week", and it sinks this. Any pattern that buys strength on a 1-10
   day horizon is fighting it.
3. **The p-values only became interpretable with the clustering-aware null.** These signals
   fire 2.2 names at a time on market-wide days; a per-name random-sample null would have
   made the h=1 result look far more significant than it is.

Recommendation unchanged from the momentum study: the index / trend-following track
(buy-hold vs 200d filter vs volatility-scaled exposure, tax-aware) remains the only clean,
survivorship-free effect found so far. If short-horizon patterns are to be revisited, the
candle-strength ladder above says to test *weakness*-based entries — but only with the
2013-2019 vs 2020-2026 instability treated as the primary hypothesis to disprove, not as a
footnote.

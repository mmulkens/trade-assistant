# Benchmark Reality-Check & "Follow-the-Leader" Momentum Study — 2026-07

Context: an exhaustive study (`vcp_refinement_study_2026-07.md`) established that
Strategy C (VCP) has no findable entry-selection edge. This note asks the harder
question — **does any of our systematic effort beat just owning the market?** — and
explores a cross-sectional momentum ("follow the leader") alternative.

**Bottom line:** (1) Strategy C badly lags the S&P 500 on return *and* risk-adjusted
return. (2) Naive short-horizon momentum ("top-1 of the week") is catastrophic.
(3) Intermediate-horizon diversified momentum (3-12 month) is the first thing we've
found that beats the index on return — but the backtest is heavily survivorship-
inflated and noise-dominated, so the numbers are not to be trusted at face value.

Windows: **Parts A-B use 2021-07-20 → 2026-07-20 (5y)**; **Parts C-D use 2013-10 →
2026-07 (~13y)** — stated per part.

---

## Glossary

**Financial terms**
- **CAGR** — Compound Annual Growth Rate: the constant yearly rate that turns the
  start equity into the end equity. `(end/start)^(1/years) − 1`.
- **Max drawdown (maxDD)** — the largest peak-to-trough drop in the equity curve
  (e.g. −25% = fell 25% from a high before recovering). Our risk measure.
- **return/DD (a Calmar-style ratio)** — total return (or CAGR) ÷ max drawdown; a
  crude risk-adjusted score. Higher = more return per unit of pain.
- **Buy-and-hold** — buy once, never trade; the passive benchmark.
- **Beta / market beta** — exposure to the market's overall move; being invested at
  all earns beta. "Excess over the index" strips beta to isolate skill.
- **Momentum (cross-sectional / relative)** — the tendency of recent *winners* to
  keep outperforming recent *losers*; here, "hold the top-N by trailing return."
- **Short-term reversal** — the opposite effect at *short* horizons (~1 week-1 month):
  recent big movers tend to *reverse*. Why "top-1 of the week" fails.
- **Trend template (Minervini)** — a checklist defining a Stage-2 uptrend (price above
  rising 50/150/200-day SMAs, near 52-week high, well above 52-week low). Our momentum
  *universe* filter.
- **Regime filter** — a binary market on/off switch (e.g. invest only when the S&P is
  above its 200-day SMA / the benchmark MACD isn't red).
- **Volatility scaling** — a *continuous* exposure dial set by the *strategy's own*
  recent volatility (scale down when choppy); different from a directional regime filter.
- **Survivorship bias** — testing only on companies that *survived* to today (delisted
  losers absent) → inflates results. The central caveat of Parts C-D.
- **Excess return** — strategy return minus a benchmark's; used to strip beta (vs
  ^GSPC) or beta + survivorship (vs equal-weight of the same universe).
- **Equal-weight vs cap-weight** — equal-weight puts 1/N in each name; cap-weight (the
  S&P 500 index) weights by company size, so mega-caps dominate.
- **Point-in-time membership** — using the index constituents *as they were* on each
  historical date (survivorship-clean), vs today's list held backwards (biased).
- **R (risk multiple), 1R / 2R** — 1R = the initial risk (entry − stop). +2R = a profit
  of twice the initial risk; −1R = a full stop-out.
- **MFE (Maximum Favorable Excursion)** — the peak unrealised gain a trade reaches
  before it's closed; a proxy for "how far it ran."
- **Win rate / profit factor** — % of trades that win / (gross profit ÷ gross loss).
- **Turnover** — the fraction of the portfolio replaced at a rebalance; drives tax.
- **TOB** — the Belgian Tax on Stock Exchange Transactions (here 0.35% per side, 0.70%
  round-trip), applied to every buy and sell.

**Technical / method terms**
- **SMA / EMA** — Simple / Exponential Moving Average (the Trend Template uses SMAs;
  the signal engine's EMAs are separate).
- **ATR (Average True Range)** — a volatility measure (average daily range, Wilder-
  smoothed); used for stop distances and the ATR trailing stop.
- **ATR trailing stop / 3-step stop** — our existing exit: initial stop = min(10-bar
  swing low, entry − 2×ATR), capped at 12% below entry; after +1.5R it trails at
  `peak − multiple×ATR`, ratcheting up only.
- **Dollar volume / turnover screen** — `close × volume`; ranking by trailing-252-day
  average dollar volume proxies for size/liquidity (top-K = the most-traded names).
- **Lookback (L) / skip-recent-week** — the trailing window for the momentum signal
  (1-4 quarters); "skip" ends the window 5 days early to avoid short-term-reversal
  leakage.
- **Basket (top-N) / rebalance** — the N names held; re-selected every R trading days.
- **Rank / percentile** — cross-sectional ordering across all tickers on a date (e.g.
  RS-rank = a stock's trailing-return percentile vs the universe).
- **Train / test (out-of-sample)** — tune parameters on one period, validate on a
  held-out later period; guards against curve-fitting.
- **Point-biserial correlation** — correlation between a continuous feature and a
  binary outcome (win/loss); used in the VCP feature study.
- **VCP** — Volatility Contraction Pattern: a base of progressively tighter pullbacks
  before a breakout (Strategy C/D's setup).

---

## Part A — The benchmark reality-check

| | total return | CAGR | max DD | return/DD |
|---|---|---|---|---|
| **S&P 500 buy-and-hold** | **+72.2%** | +11.5%/yr | −25.4% | 2.84 |
| S&P 500, hold-above-200d-SMA else cash | +50.6% | +8.5%/yr | −19.7% | 2.57 |
| **Strategy C (terminal 7%, run `372eb235`)** | **+8.26%** | +1.6%/yr | −4.58% | 1.80 |

**Strategy C is beaten ~6-9× on return, and it loses even on risk-adjusted return
(return/DD 1.80 vs 2.57-2.84).** Its tiny drawdown is not skill — it is a
consequence of being **mostly in cash** (21 trades over 5y). A cash-heavy book
trivially has low drawdown; it also barely compounds. The binding problem is
**utilisation**, not setup quality.

Caveats: the window was a strong bull (one bear, 2022), which flatters
buy-and-hold; C could be a low-correlation diversifier rather than a return engine —
but at +1.6%/yr, hard to justify.

---

## Part B — "Follow-the-leader" cross-sectional momentum

### The test (exact methodology)

- **Universe:** all watchlist tickers with ≥300 bars — **2,123 names** (S&P 500 +
  Nasdaq 100 + Russell 2000, *today's* membership). Daily close + $-volume.
- **Mechanic:** at each rebalance date, rank eligible tickers by **trailing-L
  return** (`close[d] / close[d−L] − 1`), put **equal weight in the top-N**, hold
  to the next rebalance.
- **Eligibility at rebalance:** valid price at both ends of the trailing and
  holding windows, `close ≥ $5`, and `close×volume > $1M` (a liquidity floor to
  exclude penny/illiquid names).
- **Costs:** TOB tax modelled on **turnover** — `cost = (fraction of names
  replaced) × 2 × 0.35%` per rebalance (sell old + buy new). No separate slippage.
- **Regime filter (variant):** when `^GSPC close < its 200-day SMA` on the
  rebalance date, hold **cash** for that period instead.
- **Holding return:** equal-weight arithmetic mean of the selected names' actual
  returns over the period (a delisted name mid-period is treated as flat — an
  *optimistic* handling; see caveats).

### The grid — **80 configs**

`5 lookbacks × 4 basket sizes × 2 rebalance frequencies × 2 regime settings`:

| axis | values |
|---|---|
| lookback L | 1w (5d), 1m (21d), 3m (63d), 6m (126d), 12m (252d) |
| basket N | 1, 3, 5, 10 |
| rebalance | weekly (5d), monthly (21d) |
| regime filter | off, on (SPX > 200d SMA else cash) |

### Result 1 — the literal "top-1 of the week" is catastrophic

| top-1, weekly | return | CAGR | max DD |
|---|---|---|---|
| no regime | **−86.7%** | −33.2% | −98.1% |
| regime on | −87.1% | −33.6% | −96.5% |

Short-horizon "winners" **mean-revert** (documented short-term reversal): the best
1-week mover is a blown-off spike that reverses, and weekly full rotation adds
crushing tax. Loses ~87% of capital.

### Result 2 — horizon is the whole game (top-5, monthly, regime off)

| lookback | return | CAGR | max DD |
|---|---|---|---|
| 1 week | −89.8% | −36.6% | −95% |
| 1 month | −57.1% | −15.6% | −88% |
| **3 months** | **+35.0%** | +6.2% | −60% |
| 6 months | −31.0% | −7.1% | −72% |
| **12 months** | **+49.9%** | +8.4% | −52% |

Short horizons reverse; **intermediate horizons (3-12 month) show real momentum.**
Note the **non-monotonic 6-month dip** — see caveats.

### Result 3 — best configs beat the index on return (but with big drawdowns)

| config | return | CAGR | max DD |
|---|---|---|---|
| 3m, top-1, monthly, regime-on | +237.7% | 27.6% | −52.7% |
| 3m, top-1, monthly, regime-off | +197.8% | 24.4% | −66.6% |
| **12m, top-10, monthly, regime-off** | **+163.0%** | 21.3% | −40.4% |
| **12m, top-10, monthly, regime-on** | **+110.3%** | 16.0% | −31.3% |
| S&P 500 buy-and-hold (ref) | +72.2% | 11.5% | −25.4% |

The most *defensible* is the diversified **12-month / top-10 / monthly** (the
textbook 12-1-month momentum config), not the eye-popping concentrated top-1.

---

## Caveats — why NOT to trust these numbers

1. **Survivorship bias (the big one).** Universe = *today's* index membership, so
   delisted/removed losers are absent → momentum backtests are materially inflated.
   Worst in the **Russell 2000 small-caps** (high delisting). Restricting to the
   **S&P 500 large-caps** would remove most of it (large caps rarely go to zero);
   long-only top-N also dodges the *direct* loser tail, but not the
   "bought-a-winner-that-then-delisted" case.
2. **Noise-dominated / lucky window.** The grid spans −90% to +237% on parameter
   tweaks; a robust effect wouldn't swing 300 points. The non-monotonic 6-month dip
   is a symptom — one 5-year window, ~60 rebalances, concentrated baskets = large
   estimation error. No single config's number is trustworthy without **sub-period
   (yearly) consistency** checks and **diversification**.
3. **Brutal drawdowns** — even good configs draw down −31% to −67% (momentum
   crashes), far worse than the index's −25%.
4. **Multiple comparisons** — 80 configs tested; the top picks are partly luck.
5. **Tax/slippage** — modelled on turnover only; real slippage on a 2,000-name
   book could bite more.

---

## Verdict & next steps

- **Drop the weekly / top-1 idea** — it's the short-term-reversal trap (−87%).
- **Intermediate-horizon, diversified momentum is the first real directional edge
  found in this project** (VCP had none) — but it must be **de-biased** before it's
  believable.
- **Proper momentum study (recommended):** restrict to the **S&P 500 large-cap
  universe**, **top 20-50** basket (kills both survivorship *and* variance),
  intermediate lookback (3-12m), monthly rebalance, regime + drawdown control, and
  **per-year consistency** as the acceptance test — not aggregate return.
- **Parallel track:** the leveraged-index-trend idea ("risk-on / leveraged above
  the 200-day, cash when choppy") — simple, robust, low survivorship risk.

See [[project-strategyc-tuning]] (VCP null result) and
`vcp_refinement_study_2026-07.md`.

---

## Part C — 13-year extended momentum study (de-biased, out-of-sample)

Part B was a 5-year, full-universe (incl. Russell 2000) sweep that came back
**noise-dominated** (the grid swung −90%→+237% on parameter tweaks; a robust effect
would not). Part C re-runs momentum the *right* way, addressing every weakness at
once: a longer window, a large-cap universe (less survivorship), diversified
baskets (less variance), and — critically — **judging by robustness, not by the
single best cell.**

### What changed vs Part B

| | Part B (5y) | Part C (13y) |
|---|---|---|
| Window | 2021-07 → 2026-07 (5y) | **2013-10 → 2026-07 (~13y, 3 regimes)** |
| Universe | 2,123 (incl. Russell 2000 small-caps) | **513 (S&P 500 + Nasdaq 100 only)** |
| "Top-K" screen | fixed price/$-vol floor | **point-in-time top-K by trailing-252d $-volume** |
| Lookback | 1w–12m | **1–4 quarters × {straight, skip-recent-week}** |
| Judged by | aggregate CAGR | **per-year consistency + marginal effects + 2013-19/2019-26 train-test + robust plateaus** |

The 13 years were already cached (the 5y was a `sim_start` clip, not a data limit).
Data starts 2012-10; after a 1-year lookback warm-up the tradeable window is
2013-10 → 2026-07. Going pre-2012 was rejected: it worsens survivorship (today's
members over 20y = the winners) and many Nasdaq 100 names hadn't IPO'd.

### Method (exact)

- **Universe:** S&P 500 + Nasdaq 100 = 513 cached names (today's membership).
- **Liquidity/size screen (point-in-time):** at each rebalance, rank names by
  **trailing 252-day average dollar-volume**, keep the **top K ∈ {500, 200, 100,
  50, 20}** (K=500 ≈ all; K=20 ≈ mega-caps only). Turnover is a *proxy* for
  size/liquidity (we lack point-in-time index-rank data).
- **Momentum signal:** trailing-L return, **L ∈ {1Q=63d, 2Q=126d, 3Q=189d,
  4Q=252d}**, computed **straight** (`close[d]/close[d−L]−1`) or **skip-recent-week**
  (`close[d−5]/close[d−L]−1`, the classic skip to avoid short-term-reversal leakage).
- **Selection:** among screened names, take the **top N ∈ {1, 3, 5, 10}** by
  momentum, **equal weight**, `price ≥ $5`.
- **Rebalance:** every **5 / 10 / 21** trading days (weekly / bi-weekly / monthly).
- **Regime filter (variant):** hold **cash** when `^GSPC < its 200-day SMA`.
- **Costs:** TOB tax on **turnover** (`fraction of names replaced × 2 × 0.35%`) each
  rebalance. A mid-period delisting is treated as flat (optimistic).
- **Grid:** 5 K × 4 N × 4 L × 2 skip × 3 rebalance × 2 regime = **960 configs.**

### Result 1 — marginal effect of each dimension (median over all other settings)

This is the robust read — it averages out the luck of any single cell.

| dimension | value → median CAGR / median maxDD / median % positive-years |
|---|---|
| **basket N** | 1 → +25% / **−77%** / 57% · 3 → +31% / −52% / 71% · 5 → +26% / −45% / 79% · **10 → +21% / −38% / 86%** |
| **lookback** | 1Q → +20% / 71% · 2Q → +25% / 71% · **3Q → +30% / 79%** · 4Q → +29% / 79% |
| **rebalance** | wk → +21% / −54% / 71% · 2wk → +26% / 71% · **mo → +28% / −44% / 79%** |
| **universe K** | 20 → +23% / 79% · 50 → +23% / 79% · 100 → +21% / 71% · 200 → +29% / 71% · **500 → +38% / 71%** |
| **skip** | skip-1w → +26% (marginally > straight +24%) |
| **regime** | off → +30% · on → +22% (filter costs return; barely helps DD) |

**Every axis moves the way momentum theory predicts** — that smoothness (vs Part B's
jaggedness) is the actual signal that the effect is real:
- **Diversification (higher N) is the single biggest lever on *quality*:** N=1 → −77%
  DD & only 57% positive years (a lottery); **N=10 → −38% DD & 86% positive years.**
- **Intermediate lookback (3-4Q) > short (1Q)** — textbook momentum.
- **Monthly > weekly** (weekly churns tax and drawdown for lower return) — also the
  tax-friendly choice.
- **Broad universe > mega-cap-only** on return — momentum needs *dispersion*, and the
  top-20/50 mega-caps are too efficient. (K=20/50 are marginally *more consistent*,
  though — a real tradeoff.)
- **Regime filter** and **skip-recent-week** are minor for a diversified basket.

### Result 2 — the robust plateau (the config to build around)

Filtering to **≥70% positive years AND positive in both train (2013-19) and test
(2019-26)**, a stable cluster emerges — **broad universe, N=10, 2Q lookback,
monthly** (neighbors with skip/regime on/off all cluster nearby → a plateau, not a
spike):

| K | N | look | reb | regime | CAGR | maxDD | pos-yrs | train / test CAGR |
|---|---|---|---|---|---|---|---|---|
| 500 | 10 | 2Q | mo | on | 38.2% | **−29%** | **93%** | 20.5 / 45.9 |
| 500 | 10 | 2Q | mo | off | 44.2% | −30% | 93% | 17.9 / 58.8 |
| 500 | 10 | 2Q | mo | on | 36.8% | −28% | 93% | 19.2 / 44.7 |

Diversified, **S&P-like drawdown (~−29%)**, positive in **93% of 13 years** and in
*both* halves. This is the investable region.

For contrast, the **top configs by raw CAGR** are all concentrated (N=1) and *not*
robust — e.g. K500/N1/4Q/mo/off = **74% CAGR but −62% DD**, and train 18% / test
**115%** (see below). High headline, terrible drawdown, wildly time-imbalanced.

### Result 3 — the dominant caveat: survivorship inflation + time-concentration

**Do not believe the absolute CAGRs (30-44%).** No diversified large-cap momentum
strategy compounds at 40%/yr for 13 years — documented momentum premiums are ~a few
%/yr over the market. Two independent tells:
1. **Survivorship:** the universe is *today's* 513 members — the winners of the
   2010s-2020s. Their 13-year momentum backtest is massively upward-biased.
2. **Time-concentration:** in the train/test split, **every strong config's test
   half (2019-26) dwarfs its train half (2013-19)** — often 2-6× (e.g. 20% → 46%,
   18% → 115%). The returns lean heavily on the 2020-21 and 2023-25 momentum booms.

**Believe the *structure*, not the *magnitude*.** Trustworthy: momentum is real and
robust; diversify (N≥10); 2-4Q lookback; monthly; broad universe. The *live* edge is
a modest premium over the index at roughly index-like drawdown — far smaller than
these numbers, but real, and the first genuine edge found in this project (VCP had
none).

### Result 4 — rank-weighting evidence (your later question)

Per-position mean forward return, canonical top-10 basket (K100 / 4Q / monthly),
rank 1 = highest momentum:

```
r1 +3.2%  r2 +4.6%  r3 +3.7%  r4 +2.8%  r5 +3.4%  |  r6 +1.6%  r7 +0.4%  r8 +0.5%  r9 +0.8%  r10 +2.3%
```

**Weak support for a top-tilt:** ranks 1-5 (~+3.5% avg) beat ranks 6-9 (~+0.8%), so
overweighting the higher-momentum names would have added a little — but it's noisy
(rank-2 > rank-1; rank-10 bounces). A mild tilt, not a strong gradient.

### Conclusions & next steps

1. **Momentum is the first structurally-robust edge in this project.** Adopt the
   plateau: broad universe (top 200-500), **N ≈ 10-20**, **2-4Q** lookback,
   **monthly**, skip-recent-week; regime filter optional (marginal).
2. **Get an honest edge estimate** — measure momentum as **excess return over the
   S&P 500** (relative return cancels much of the survivorship-driven market beta),
   and/or a long-top-vs-short-bottom-decile spread. That number, not the +40% CAGR,
   is what to plan around.
3. **Optional mild rank-tilt** toward the top of the basket.
4. **Then:** a tax-aware live design (monthly rebalance already helps; the diversified
   N=10-20 basket keeps turnover and single-name risk manageable).

Runs were session-scratch (ephemeral); reproduce from the method above. See
`project-strategyc-tuning` and `project-wf-vectorized-fastpath`.

---

## Part D — Does the momentum edge survive scrutiny? (trailing stop + survivorship de-bias)

Part C found a *structurally robust* momentum result and flagged the survivorship
caveat. Part D does the two things that decide whether it's a real, tradeable edge:
(1) can we improve it with our existing stop logic, and (2) what is the edge once
survivorship and market beta are stripped out. **The answer to (2) is the headline
of this whole document: after a proper de-bias, the momentum *selection* edge is
approximately zero.**

### D.1 — Trailing stop on the momentum basket: it *hurts* (don't do it)

Hypothesis: bolt our existing ATR trailing-stop (the real `sim_pm`/`driver` logic —
3-step initial stop → 1.5R trail trigger → ATR-bucket trail, gap-aware, exactly as
C/D use) onto the momentum basket to cut drawdown. Config K500/N10/2Q-skip1w/monthly:

| regime | exit | CAGR | maxDD | pos-yrs | stops/mo |
|---|---|---|---|---|---|
| off | **hold** | **44.2** | −29.6 | 93% | 0 |
| off | ATR-trail | 27.9 | −27.3 | 86% | **5.4** |
| on | **hold** | **38.2** | −29.2 | 93% | 0 |
| on | ATR-trail | 24.9 | −25.4 | 93% | **4.5** |

**Verdict: the stop slashes return (~−35% of CAGR) for a 2-4pt drawdown improvement;
risk-adjusted return (return/DD) drops from ~1.5 to ~1.0.** The smoking gun is
**stops/mo ≈ 5 of 10** — half the basket stops out *every month*. The ~12% hard-cap
is well inside a momentum leader's normal monthly range, so it trips on noise, sells
the winner, sits in cash, and misses the continuation (then re-buys, paying tax). It
cuts exactly the trend-riding that *is* the edge, and can't fix the drawdown anyway
because those are correlated crashes with fast rebounds. No stop width helps: tighter
→ more whipsaw; wider → converges to plain hold. **Principle: the exit must match the
holding thesis — C/D's tight-swing stop is structurally wrong for a monthly momentum
rotation.** (The right drawdown lever for momentum is portfolio-level *volatility
scaling*, not per-name stops — untested here.)

### D.2 — Survivorship de-bias: decomposing the +54.5%

The train-selected config made **+54.5%/yr** out-of-sample (2021-26). The question:
how much is *skill* (stock-picking) vs. just being invested in a universe rigged to
rise? Decompose in four steps.

**Step 1 — the return is a stack of three layers.**

| layer | what it is | value (2021-26) |
|---|---|---|
| ① market beta | the S&P 500 rose | **+13.2%/yr** (^GSPC) |
| ② survivorship | holding *today's survivors* beat the index | **+2.7%/yr** extra → survivor universe = **+15.9%/yr** (equal-weight-514) |
| ③ momentum selection | picking top-10 leaders vs. holding all 514 | the remainder |

Only ③ is skill: ① is just being invested; ② is the gift of pre-selecting companies
that survived to today. (Benchmarks over the *train* half: EW-514 +18.9%, ^GSPC
+11.7%.)

**Step 2 — the two "excess" numbers are just subtractions.**
- excess over **^GSPC** = 54.5 − 13.2 = **+41.3%** → removes ① only. ^GSPC is
  *survivorship-clean* (cap-weighted, point-in-time membership), so it has no ② to
  cancel — survivorship stays *in* this number.
- excess over **equal-weight-514** = 54.5 − 15.9 = **+38.6%** → removes ① *and* ②
  (EW-514 is equal-weight buy-hold of *today's* survivors, so it shares the strategy's
  survivorship). First cut at "pure ③." (The two benchmarks differ in *weighting* and
  *survivorship treatment* — not "±14 Nasdaq names.")

**Step 3 — +38.6% is still fake, because momentum's survivorship isn't "average."**
EW-514 removes the *average* survivorship of the universe. But momentum piles into the
*biggest* winners = the *extreme* survivors, so it carries *more* survivorship than
average, and EW-514 only cancels the average dose. To expose the leftover, run the
**same strategy** on universes with less and less survivorship (mega-caps almost never
delist; mid-caps do):

| universe (N=10) | survivorship | train excess-over-EW | **test excess-over-EW** |
|---|---|---|---|
| K=500 (broad, many mid-caps) | high | +7.6% | **+30.7%** |
| K=200 | | +0.9% | +11.1% |
| K=100 | | −1.9% | +3.4% |
| K=50 | | −0.8% | +2.5% |
| K=20 (mega-caps) | ~none | −0.3% | **+2.3%** |

As the survivorship-heavy mid-caps are removed, the "edge" **melts from +30.7% to
+2.3%.** That collapse *is* the proof: real skill wouldn't evaporate when you remove
dead-company bias — it would stay roughly flat across K.

**Step 4 — the honest number.** The least-biased slice (mega-caps) is the trustworthy
one: momentum selection there beats holding the universe by **~+2.3%/yr in test and
−0.3%/yr in train** — essentially **zero, and not even consistently positive.** The
headline +30-38% was ~95% survivorship + beta.

**Verdict:** stripped of beta and survivorship, momentum *selection* adds ≈ nothing
robust — picking the leaders barely beat (and in training slightly *lost* to) just
owning the whole survivor universe equally. (Correction to Part C: the raw numbers
said "first real edge"; the de-biased numbers do not.)

**Caveat:** the mega-cap slice vs equal-weight-*514* isn't perfectly apples-to-apples
(EW-514 has a mid-cap tilt), and a *fully* clean test needs **point-in-time index
membership** (who was actually in the index on each date) plus **delisted stocks'
price data** — neither in the cache. But the direction — strip survivorship, the edge
collapses — is unambiguous. (A WRDS S&P-500 constituent-changes file, 2010-2022, was
later obtained to attempt exactly this reconstruction — see follow-up work.)

### D.3 — Meta-conclusion & scoreboard

Both systematic stock-*selection* edges chased this session fail rigorous testing:
**VCP** (no edge even raw) and **momentum** (no edge after de-bias). What actually
worked is the simplest thing — owning the index:

| approach | return (window) | CAGR | max DD |
|---|---|---|---|
| S&P 500 buy-and-hold (2021-26) | +72% | 11.5% | −25% |
| hold-above-200d-SMA else cash (2021-26) | +50.6% | 8.5% | −20% |
| Strategy C (VCP) | +8% | 1.6% | −4.6% |
| momentum, **clean selection edge** | — | **~0-2.5%/yr over universe** | — |

**The honest lesson of this whole investigation: there is no easily-findable stock-
selection alpha in this universe/window, and the dumb approaches (index ± a trend
filter) beat the clever ones.** Recommended next direction: build the **index /
trend-following** track properly (buy-hold vs 200d-filter vs leveraged-when-trending),
tax-aware — the only clean, robust, survivorship-free edge found here.

Reproduce from the methods above (scripts were session-scratch). See
`project-strategyc-tuning` and `project-wf-vectorized-fastpath`.

---

## Part E — Point-in-time reconstruction (survivorship, resolved directly)

Part D's de-bias argued *circumstantially* — from the K-ladder — that the momentum
"selection edge" is manufactured by universe breadth, i.e. **survivorship**. This part
tests that **directly**, by reconstructing who was actually in the S&P 500 on each day
from a WRDS "S&P 500 changes over time" export (`data/sp500_changes.txt`, add/remove
events 2010-2022). The full pipeline and code are **persisted in `sandbox/`**
(`parse_membership.py` → `fetch_fallen_angels.py` → `momentum_pit.py`, narrated in
`sandbox/README.md`) — this section replaces the earlier pseudocode reference.

### E.1 — The three biases being attacked

- **① inclusion look-ahead** — today's list held from 2013, so names added later (because
  they grew huge) are held *before* they joined. Fixed by a point-in-time (PIT) membership
  mask; needs **no new data**.
- **② fallen-angel omission** — names that were members then dropped out are absent from
  today's list. Fixed by adding them during their real tenure; needs a price fetch.
- **③ dead omission** — delisted/acquired names. Fixable only if their prices survive.

Scope agreed: reconstruct ①+② cleanly, quantify ③ as a known gap.

### E.2 — Reconstruction, and the data reality

The changes file is **changes-only**: names in the index the whole window with no event
(AAPL, MSFT, XOM, …) don't appear at all, so membership must be built as *(today's-list
names never in the file — the "always-in core")* ∪ *(dated spells with Start ≤ d ≤ End)*.
Result: **~742 ever-members** for 2013-2022 vs **499** in today's survivor list —
**~1/3 of members are missing** from a survivor-only backtest.

**The ③ wall.** Yahoo **purges delisted history entirely**. Of 268 fallen-angel fetches
only **97 recovered** — and every miss is an acquired/bankrupt name (Cerner, Newfield,
Discovery, Covidien, St Jude, Praxair, **Twitter**, Windstream …); the recoveries are all
*still-trading* names (PVH, CLF, DINO, MOH, ETSY, CZR). So even knowing exactly who left,
the dying losers — the bias that matters most for momentum — remain unrecoverable without a
survivorship-free source (CRSP).

### E.3 — Result (2013-2022, S&P 500 only; robust config N10 / 2Q-skip1w / monthly / regime)

```
    K |       BIASED (survivor-only)       |       CLEAN (point-in-time)
      |      mom      EW     xEW   xGSPC   |      mom      EW     xEW   xGSPC
   500|     22.7    17.9    +4.8   +12.2  |     11.3    14.0    -2.7    +0.9
   200|     13.1    17.9    -4.8    +2.7  |      6.7    14.0    -7.3    -3.7
   100|      8.9    17.9    -9.0    -1.5  |      4.7    14.0    -9.3    -5.8
    50|     10.0    17.9    -7.9    -0.4  |      5.5    14.0    -8.5    -4.9
    20|     10.3    17.9    -7.6    -0.1  |      5.5    14.0    -8.5    -4.9
```
`xEW` = momentum CAGR − equal-weight of *its own universe* = the selection edge; `^GSPC` = +10.4%.

1. **Raw momentum CAGR was ~half survivorship** — 22.7% → **11.3%** at K500 (both legs on the
   same universe, so unambiguous).
2. **The apparent edge inverts sign** — the +4.8% excess-over-equal-weight at broad K becomes
   **−2.7% once membership is point-in-time**, and stays negative down the whole K-ladder.
   The "+30-38% excess" headline of Part D **was survivorship** — now confirmed *directly*.
3. **Against the cap-weighted index, clean momentum barely ties at best (+0.9%)** and loses at
   every narrower K — and that is *before* momentum's heavy turnover tax.

### E.4 — Honest caveat (which way the residual gap cuts)

The clean universe still omits the **171 purged delisted spells** (③) — disproportionately the
*worst* losers. Because those names would sit in the equal-weight **denominator** while dying,
including them would push PIT-EW *down*, making `xEW` **less** negative. So −2.7% is, if
anything, *pessimistic* for momentum: this does **not** prove the edge is strictly negative — it
proves the *large positive* edge was an artifact, and that any residual behaves as
**loser-avoidance**, not winner-selection. Loser-avoidance scores as alpha only against an
equal-weight index that holds the dying names; against the **cap-weighted** index (which already
under-weights small distressed names to ~nothing) momentum doesn't win — so for a real
"basket vs own-the-index" choice the conclusion is unchanged.

This closes the open caveat of the old technical section ("a truly clean test needs point-in-time
constituents — not available"): we built it, and **the momentum selection edge does not survive**.
Consistent with the VCP null result (`project-strategyc-tuning`).

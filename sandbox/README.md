# Sandbox — Survivorship-bias reconstruction of the momentum study

Research scripts (persisted, not production) that answer one question left open by the
momentum/benchmark study (`walk_forward/sim_results/benchmark_momentum_study_2026-07.md`):

> The de-bias analysis (Part D) argued — from a *circumstantial* K-ladder — that the
> momentum "selection edge" was manufactured by universe breadth, i.e. **survivorship**.
> Does a **direct** point-in-time reconstruction of who was actually in the S&P 500 each
> day confirm it?

Source data: `data/sp500_changes.txt` — a WRDS "S&P 500 changes over time" export
(add/remove events, 2010-2022). Run everything **from the repo root**.

---

## The three biases we're attacking

| | bias | fix | data needed |
|---|---|---|---|
| **①** | *inclusion look-ahead* — today's list held from 2013, so names added later (because they grew huge) are held before they joined | point-in-time membership mask | **none** — uses prices we already have |
| **②** | *fallen-angel omission* — names that were members 2013-2017 but dropped out are absent from today's list | add them during their real tenure | fetch (if still trading) |
| **③** | *dead omission* — names that delisted/were acquired | add them during their tenure | fetch (usually **impossible**, see below) |

Agreed scope: reconstruct **①+②** cleanly first, quantify **③** as a known gap.

---

## Pipeline

### 1. `parse_membership.py` → `out/`
Parses the changes file into membership **spells** and reconstructs point-in-time (PIT)
membership. **Critical gotcha:** the file is *changes-only* — names that sat in the index
the whole window with no event (AAPL, MSFT, XOM, KO, …) **do not appear at all** (verified
by grep). So membership must be built as:

```
member(d) = { today's-list names never in the file }   # the "always-in core"
          ∪ { file spells where Start ≤ d ≤ End }       # dated spells
```

Result: **326 always-in core + ~416 dated-spell names ≈ 742 ever-members** for 2013-2022,
versus **499** in today's survivor-only list — **~1/3 of the ever-members are missing**
from a survivor-only backtest. Outputs: `spells.csv`, `always_in_core.txt`, `to_fetch.csv`,
`classification.txt`.

### 2. `fetch_fallen_angels.py` → `cache_delisted/`, `out/fetch_coverage.csv`
Sources prices for the fallen-angel spells not already in `./cache`. For each spell it tries
every historical ticker variant (+ `-B`/`-A` dual-class retries) and keeps whichever returned
series actually **covers the spell's `[Start,End]` window** — a filter that rejects both dead
names and ticker-reuse.

**Key finding — the ③ wall.** Yahoo **purges delisted history entirely**: only **97/268**
fetch-spells were recovered, and every miss is an acquired/bankrupt name (Cerner, Newfield,
Discovery, Covidien, St Jude, Praxair, **Twitter**, Windstream …). Recovered names are all
*still trading* (PVH, CLF, DINO, MOH, ETSY, CZR). So even knowing exactly who left, **~64%
of removals are unrecoverable from Yahoo** — the bias that matters most (dying losers) stays
a hard gap. A survivorship-free source (CRSP) would be needed to close it.

### 3. `momentum_pit.py` → `out/momentum_pit_results.csv`
Runs the **same** momentum engine (robust config: N=10 / 2Q lookback / skip-recent-week /
monthly / regime filter) on two universes over 2013-2022, and reports momentum CAGR as
**excess over the equal-weight benchmark of its own universe** (the selection edge):

- **BIASED** — today's 499 survivors, held all period (no mask).
- **CLEAN** — PIT membership (①), with recovered fallen angels (②), each held only during
  its real index tenure.

Includes a data-sanity step that drops ticker-reuse contamination (e.g. `LOM` at
+171,860%/day — an old ticker now reused by a micro-cap) and winsorises the EW at ±50%.

---

## Result (2013-2022, S&P 500 only)

```
    K |       BIASED (survivor-only)       |       CLEAN (point-in-time)
      |      mom      EW     xEW   xGSPC   |      mom      EW     xEW   xGSPC
  500 |     22.7    17.9    +4.8   +12.2   |     11.3    14.0    -2.7    +0.9
  200 |     13.1    17.9    -4.8    +2.7   |      6.7    14.0    -7.3    -3.7
  100 |      8.9    17.9    -9.0    -1.5   |      4.7    14.0    -9.3    -5.8
   50 |     10.0    17.9    -7.9    -0.4   |      5.5    14.0    -8.5    -4.9
   20 |     10.3    17.9    -7.6    -0.1   |      5.5    14.0    -8.5    -4.9
```
`xEW` = momentum CAGR − equal-weight of its own universe = the selection edge. `^GSPC` = +10.4%.

**What it shows (direct confirmation of the earlier circumstantial claim):**

1. **Raw momentum CAGR was ~half survivorship** — 22.7% → **11.3%** at K500 (both legs on the
   same universe, so this is unambiguous).
2. **The apparent edge inverts sign.** The +4.8% excess-over-equal-weight at broad K flips to
   **−2.7% once membership is point-in-time**, and stays negative down the whole ladder. The
   "+30-38% excess" headline from the biased study **was survivorship**.
3. **Vs the realistic passive benchmark (cap-weighted `^GSPC`), clean momentum barely ties at
   best (+0.9%) and loses at every narrower K** — and that is *before* momentum's heavy
   turnover tax (TOB 0.35%/side, ~5 names/month). The index still wins.

**Honest caveats (which way the residual gap cuts):**

- The clean universe still omits the **171 purged delisted spells** (③) — disproportionately
  the *worst* losers. Because those names would sit in the equal-weight **denominator** while
  dying, including them would push PIT-EW *down*, which would make momentum's `xEW` **less
  negative** — i.e. our −2.7% is if anything pessimistic for momentum. So this analysis does
  **not** prove momentum's edge is strictly negative; it proves the *large positive* edge was
  an artifact, and that any residual is small and behaves as **loser-avoidance**, not
  winner-selection.
- Loser-avoidance only scores as alpha against an *equal-weight* index that holds the dying
  names. Against the **cap-weighted** index (which already under-weights small distressed
  names to ~nothing), momentum doesn't win — so for a real "basket vs own-the-index" choice,
  the conclusion is unchanged.
- Recovered fallen-angel data is Yahoo-quality (some short windows, occasional glitches under
  the 100%/day drop threshold); the direction and magnitude of the effect are robust to this.

**Bottom line:** point-in-time reconstruction **confirms** there is no large, harvestable
stock-*selection* alpha in this universe/window. Consistent with the VCP null result
(`project_strategyc_tuning`) and the momentum de-bias (`project_momentum_benchmark`).

---

## Q2 — blended-score re-tune (`momentum_blend_tune.py`)

Does a smarter rank earn a real out-of-sample edge on the clean lab? The selection score is
a weighted blend of cross-sectional percentile ranks:

```
score = 1.0·rank(momentum) + b·rank(freshness) + c·rank(structure)
```
- **freshness** = recent-leg return − older-leg return (penalises stale momentum: "up 60% but
  all of it a quarter ago").
- **structure** = count of satisfied Minervini trend-template conditions (0..9).

Grid: K{500,200,100} × N{10,20} × look{126,189,252} × skip{0,5} × (b,c)∈{0,.5,1}² = **324
configs**; pick on **train 2013-2019**, look at **test 2020-2022** once; objective = net-of-tax
excess over `^GSPC` (with xEW sign-check + Calmar guard). `b=c=0` = pure momentum baseline.
(`pit_common.build_pit()` builds + snapshots the PIT universe so all 324 configs reuse it.)

**Result — no harvestable selection edge, blended or not:**

- **In-sample: 0 / 324 configs beat `^GSPC` *or* PIT-EW** net of tax (best train xGSPC = −0.7).
  No blend of momentum/freshness/structure produces an in-sample edge to select on.
- **Train→test transfer is noise:** rank-correlation **0.21**; the 5 best *test* configs ranked
  **87–218 of 324 on train** — unfindable in-sample. So any test outperformance is not harvestable.
- **One weak hint:** freshness (b>0), *not* structure, mildly lifts median test xGSPC
  (blend +1.1 vs pure +0.3) and dominates the top-test cluster — plausibly **crash-avoidance** in
  the 2020/2022 reversals. But it is read off the test window, is absent in-sample, and is exactly
  the crash-avoidance effect the ③ data-gap prevents us from validating. **Structure (Minervini)
  shows no consistent benefit** (marginal slightly negative).

**Conclusion:** the blended rank does **not** overturn the null. Consistent with the whole
arc — VCP (no edge raw), momentum (no edge after de-bias / PIT reconstruction), and now a
smarter rank (no in-sample edge, noise transfer). The only thing that ever helps is
crash/loser-avoidance, which is a **trend/regime** effect, not stock-*selection* alpha — so the
index / trend-following track remains the recommended direction.

---

## `statistisch_toetsingsraamwerk_NL.md` — theory note (Dutch)

Explains Timothy Masters' permutation-testing methodology (bar permutation, the exchangeability
null, why drift is preserved, the re-optimise-inside-every-permutation rule) and the 4-step
development process, plus the proposed two-tier framework for this repo. Written in Dutch as a
reference for the project owner; the design decisions in Deel 5 are still open.

---

## Unrelated tenant: `marubozu_macd.py`

Not part of the PIT pipeline — a standalone **event study** of a "MACD below zero + histogram
red-but-rising + bullish Marubozu" reversal pattern on a short watchlist of highly liquid names
(and on `^GSPC`), asked 2026-08. Verdict: **no edge** — the below-zero MACD is a mild positive,
the Marubozu requirement is a measurable negative, and they cancel. Full writeup:
`walk_forward/sim_results/marubozu_macd_study_2026-08.md`.

Reusable bit: `perm_pvalue()` implements a **common-shift permutation null** (shift the whole
event mask in time identically for every ticker, preserving cross-sectional clustering) evaluated
exactly at all offsets by FFT cross-correlation instead of by sampling. Any future signal study on
clustered events should use that null rather than a per-name random draw, which understates the
variance.

## Outputs / regenerate
```
python sandbox/parse_membership.py       # -> out/spells.csv, always_in_core.txt, to_fetch.csv
python sandbox/fetch_fallen_angels.py    # -> cache_delisted/, out/fetch_coverage.csv  (network)
python sandbox/momentum_pit.py           # -> out/momentum_pit_results.csv        (biased vs clean)
python sandbox/momentum_blend_tune.py    # -> out/momentum_blend_results.csv       (Q2 blended rank)
python sandbox/marubozu_macd.py --top 200   # -> out/marubozu_events.csv           (pattern study)
```
`pit_common.py` is the shared, snapshotted PIT reconstruction (out/pit_cache/). `cache_delisted/`,
`out/` are regenerable artifacts (safe to gitignore).

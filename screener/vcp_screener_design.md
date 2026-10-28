# VCP Screener — Design Specification

**Status:** v1 design brief (for coding-agent handoff)
**Owner:** Matthi
**Date:** 2026-10-19
**Scope:** Standalone daily VCP screener producing a ranked watchlist across US + EU equities. Screening-only (no execution path).

---

## 1. Purpose & positioning

A once-daily screener that surfaces US and EU equities exhibiting a Volatility Contraction Pattern (VCP), ranked for manual review. It is **not** a trading strategy: it emits a watchlist, not executable signals.

This module is also the **proving ground for the breakpoint base-detector** — built here first because it runs once daily (cost is tolerable), has no execution stakes, and can log diagnostics for later calibration. Metrics that empirically earn their place may subsequently be *promoted* into an executable WF trading-strategy gate; that promotion is out of scope for v1.

---

## 2. Module placement & architecture

- **Separate `screener/` module.** Not registered as a WFS strategy (A/B/C/D). It must not enter the WF hot loop — the breakpoint optimization is O(candidate-knots) per name and belongs in a once-daily pass only.
- **Built on shared primitives.** Indicator math is imported from `shared/` (e.g. `pm_math.py`); no reimplementation of MAs/ATR/ranges. The screener reuses the signal engine's indicator computation, not a parallel copy.
- **Mirrors the two-phase shape** for familiarity and predicate portability:
  - `prepare(tickers)` — pre-compute all indicators once over full history, reading the **real Parquet cache** (never via the Walker). Same sim/production data-path discipline as the signal engine.
  - `scan(prepared, as_of_date)` — slice and apply gates with no recomputation.
- **Own entry point & output.** Emits a ranked watchlist table (see §9), not orders.

---

## 3. Lookahead & eligibility discipline

- **`scan()` uses `prev_date`, not `sim_date`** — never see Day-D close before it is revealed.
- **`min_bars_required` = max of component requirements, not sum.** Components: breakpoint window (~200d), 200-SMA + ~1mo slope (~221d), ATR100 (100d). Global min ≈ **221 bars**; set universe eligibility accordingly per exchange.
- All gates evaluated as-of `prev_date` on the prepared series.

---

## 4. Pipeline (ordering is cost-driven)

Cheapest-and-most-eliminative gates first; the expensive optimization last; base-dependent finetuning last of all. Anything that *refines* a located base must run **after** the optimization (it needs `base_start`/`base_length`).

### Step 1 — Liquidity & structural gates (cheap, base-independent hard gates)
- FX-normalized dollar-volume: 20d median $-volume ≥ threshold (one reference currency across US + EU).
- Min price floor.
- **Minervini trend template:** price > 50 > 150 > 200 SMA; 200-SMA rising over ~1 month; price ≥ 25–30% above 52w low; price within ~25% of 52w high.

### Step 2 — Region-aware relative strength
- RS percentile rank ≥ ~70, computed against the ticker's **home-market benchmark** (US → `^GSPC`; EU → STOXX 600 or local index). RS keyed on home market; `^GSPC` is meaningless for EU names.

### Step 3 — Loose contraction pre-filter (cheap scalar shadow of the thesis)
- **Primary: ATR-contraction ratio** `ATR20 / ATR100 < threshold` (loose). Scale-free (ATR ratio → FX-irrelevant), base-independent, no repaint, reuses the ATR100 pre-contraction normalizer. Culls names not contracting *at all* before paying for the argmax.
- **Optional complement: trailing volume dry-up** (recent avg vol < base-ish avg vol) — orthogonal axis (volume vs volatility). Keep **permissive**: reject only clear distribution.
- **Keep both loose.** Each is a hard gate on the *raw* window, so a tight gate here can cull a name whose base, once located, would pass. Cull only on the unambiguous.
- **v1 open item:** Step 3 may start disabled (pipeline 1→2→4→5), added only if the post-gate survivor set makes the argmax too slow. EU expansion inflates that set, so Step 3 may earn its place as a pure speed throttle — empirical call once survivor counts are known.

### Step 4 — Breakpoint regression optimization (locate the base)
Two-segment piecewise-linear fit with an optimized breakpoint over a ~200-day window; candidate knots in roughly [-170, -30] so the consolidation start is ≥ ~30 days old.
- Maximize **left-leg slope** subject to a near-flat **right leg** (the quiet base).
- Fit on **log price** so the left slope is a %/day growth rate comparable across names and price levels.
- Use **robust regression** (Theil–Sen / quantile) so a single spike can't dominate OLS and flip the slope.
- Emit: `base_start`, `base_length = window_end − breakpoint`, left-slope, right-slope, and **R² of both segments** (a steep left leg with a poor fit is not a clean leg).
- **Breakpoint stability check:** compare the knot as-of `prev_date` vs a day or two earlier; flag large jitter as noise.
- Maximizing the left slope folds in the prior-uptrend prerequisite for free.

> **Implementation note (v1) — knot selection is min-SSE, not literal slope-max.**
> "Maximize left-leg slope" names the *goal* but is degenerate as a literal objective: a clean advance has a near-constant slope wherever the knot sits inside it, so slope-max is noise-decided — and Theil–Sen's robustness lets a base that swallows the advance's tail still read as flat (the flat majority outvotes the median). v1 therefore selects the knot by **minimum two-segment residual SSE** (the classic segmented-regression criterion) *subject to* the flat-right constraint and `left_slope > 0`. That pins the knot at the true regime change; the "steep left, flat right" shape and the prior-uptrend prerequisite are preserved as constraints, and the R² remark above is the fit-quality floor SSE/R² formalize. See `vcp_screener.md` → "Design note" for the worked example.

### Step 5 — Base-dependent finetune (the clever tricks, after the base exists)
- **Telescoping range ratios with the ordering constraint** `ratio_5_10 ≤ ratio_10_20 ≤ ratio_20_40` — an ordering, never a sum. Windows derived from **`base_length`** (nested sub-segments of the located base), not fixed constants — the whole point of Step 4.
- **Per-contraction volume dry-up** — real dry-up measured on the pullbacks within the located contractions (requires the base; distinct from the crude Step-3 trailing version).
- **Tightness as strict persistence:** every day in the final window inside a narrow band — not an averaged band.
- **Pivot geometry:** distance from pivot, final-contraction depth, base length sanity.
- All contraction depths normalized on **pre-contraction ATR100**, never in-contraction volatility (circularity).

### Step 6 — Ranking overlay (sort, never a gate)
- Sort survivors by RS rank, or later by triple-barrier model probability. A *sort*, not a hard gate. RSI / momentum level, if wanted, belongs here or as an ML input — never as an eliminative gate upstream.

---

## 5. EU expansion — data-layer requirements

- **Per-exchange calendars** (Euronext Brussels/Amsterdam/Paris, XETRA, LSE). Calendar-days eligibility and `prev_date` logic must be per-exchange — a single US calendar silently misaligns bars.
- **Region-aware benchmark** for RS (see Step 2).
- **FX normalization** of the dollar-volume gate to one reference currency. (Range/ATR ratios are scale-free → unaffected.)
- **Watchlist-only labeling:** EU hits are flagged non-actionable in the output until an execution path exists (and the TOB tax is accounted for on that side). Don't blur screening with actionability.

---

## 6. Principles honored
- Hard gates over composite scores (Steps 1–5); ranking is a separate sort (Step 6).
- Cheapest/most-eliminative first; expensive optimization last; base-dependent refinement after the base is located.
- Conservative v1: cull on the unambiguous, refine on what needs the base.
- Empirical calibration: thresholds anchored to observed distributions, not intuition.
- Lookahead discipline throughout (`prev_date`, `min_bars` = max).

---

## 7. v1 scope vs deferred
**In v1:** full pipeline 1 → 2 → (3 optional) → 4 → 5 → 6; US + EU universe; breakpoint detector with logged diagnostics; watchlist output.
**Deferred:** promoting any screener metric into an executable WF trading-strategy gate; triple-barrier probability as the ranking key (until the model is wired); leverage/parameter tuning.

---

## 8. Open items to resolve before/while coding
1. Step 3 enabled in v1, or added only as a speed throttle? (Depends on post-Step-2 survivor count.)
2. ATR-ratio threshold — stress-test logic and calibrate against observed contraction distributions.
3. Telescope sub-window derivation from `base_length` — exact split rule.
4. Reference currency for FX normalization.

---

## 9. Output schema (draft)
Per surviving name, as-of `prev_date`:
`ticker, home_market, actionable(bool), rs_rank, atr20_atr100, base_start, base_length, left_slope, left_r2, right_slope, right_r2, breakpoint_jitter, telescope_ok(bool), tightness_ok(bool), per_contraction_dryup, rank_score`

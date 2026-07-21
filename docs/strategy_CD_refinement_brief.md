# Strategy C & D Refinement Brief

**Purpose:** reduce false-positive setups and single-bar-noise fragility in the VCP quality gates, without adding new independent tunable thresholds. All changes below apply to **both Strategy C and Strategy D** — they share the same VCP gate stack (structure compression, accumulation character, volume dry-up, RS leadership); only the price/volume entry trigger differs between the two strategies.

**Motivation:** current gates evaluate only the most recent bar. A boundary-sitting ticker that crossed a threshold for the first time yesterday is treated identically to one that has been genuinely compressing for weeks. This is a likely driver of parameter fragility (small threshold changes flipping which trades qualify) and of false setups slipping through (quiet-but-not-accumulating stocks, stale advances, non-telescoping bases).

---

## 1. Structure compression — add persistence

**Current:** `structure_compression` (5d range / 20d range) evaluated on the last bar only.

**Change:** require the ratio to be ≤ `structure_compression_max` on **every one of the last N consecutive days** (strict — all N days must independently pass, not an average).

```
PASS if all(structure_compression[i] <= structure_compression_max for i in last N days)
```

- New config param: `structure_persistence_days` (default **3**)
- Reject reason: `structure_too_wide` (unchanged reason code; now checked across N bars instead of 1)
- No change to `structure_compression_max` default (0.35)

---

## 2. Accumulation character — add persistence (same N)

**Current:** `down_vol_share` (20-bar volume-weighted down-close ratio) evaluated on the last bar only.

**Change:** same persistence logic as #1, reusing `structure_persistence_days` (do not introduce a second N — keep one shared persistence config param across both gates).

```
PASS if all(down_vol_share[i] <= down_vol_share_max for i in last N days)
```

- Reuses `structure_persistence_days` (default 3) — no new config param
- Expect smaller marginal effect than #1, since `down_vol_share`'s 20-bar rolling window is already inherently smoother day-to-day than the 5-bar structure ratio
- Down-vol formula itself is **unchanged**: `close < close[1]` (prior-close comparison), divided by total window volume. This was evaluated against an alternative close-vs-open / up+down-volume formula and deliberately kept as-is.

---

## 3. RS slope — replace two-point comparison with linear regression

**Current bug/weakness:**
```python
rs_n_bars_ago = float(rs_series.iloc[-(self._rs_slope_bars + 1)])
if pd.isna(rs_n_bars_ago) or rs_today < rs_n_bars_ago:
    return False, "strategy_c:rs_slope_negative"
```
This compares exactly two points (today vs. N bars ago). A single noisy print at either endpoint flips the result.

**Change:** compute the slope via linear regression (e.g. `numpy.polyfit(range(n), rs_window, 1)` or equivalent) over the full `rs_slope_bars` window, and require the resulting slope coefficient ≥ 0.

```
slope = linreg_slope(rs_line[-rs_slope_bars:])
PASS if slope >= 0
```

- No new config param — `rs_slope_bars` (default 10) is reused as the regression window
- Reject reason: `rs_slope_negative` (unchanged)

---

## 4. Prior advance filter — new gate

**Motivation:** neither EMA chain alignment (`e21 > e50 > e100 > e200`) nor RS proximity to 52-week high distinguishes a genuine sharp advance from a slow multi-month grind. Both a "ran 60% in 10 weeks, now pausing" stock and an "drifted up 8% over 10 months" stock can pass every existing gate. VCP theory specifically requires the base to follow a real, relatively recent advance.

**Change:** require EMA spread above a threshold, using `e100` as the baseline (not `e200` — `e100` is more recency-sensitive; `e200` would still accept an advance that finished the better part of a year ago and has since gone stale).

```
ema_spread_pct = (e21 - e100) / e100
PASS if ema_spread_pct >= prior_advance_min_spread
```

- New config param: `prior_advance_min_spread` (starting default **0.12–0.15** — treat as a genuine unknown, not a confident number)
- **Also log** `(e21 - e200) / e200` alongside the e100 version on every signal (both strategies, and ideally on Strategy B signals too, consistent with existing cross-strategy diagnostic logging) — this is for empirical comparison of the two windows before locking in which one (or whether both) should gate. Do not use the e200 version to gate in this pass; log-only.
- No new indicators required — `e21`, `e100`, `e200` are already computed for EMA chain alignment.
- Reject reason: `prior_advance_insufficient`

---

## 5. Telescoping check — new gate (ordering constraint, not absolute threshold)

**Motivation:** a proper VCP shows *progressively* tighter contractions, not just a single tight ratio at the end. Add a second, longer-horizon range pair (10d/40d) and require the multi-scale ratios to shrink monotonically as the window narrows — approximates genuine multi-stage contraction without programmatically counting discrete cycles (previously rejected as too subjective).

**Note:** stacking raw ranges (`range(5) < range(10) < range(20) < range(40)`) is a mathematical tautology for nested trailing windows and carries no information — do not implement that. The signal is in the **ratios between adjacent scales**, which are not automatically ordered.

```
ratio_5_10  = range(5)  / range(10)
ratio_10_20 = range(10) / range(20)
ratio_20_40 = range(20) / range(40)

PASS if ratio_5_10 <= ratio_10_20 <= ratio_20_40
```

- Keep the existing absolute `structure_compression_max` threshold on the 5d/20d ratio **as well** — the two checks answer different questions (is it tight enough vs. did it tighten in the right shape) and both are needed.
- New indicator needed: `range_10d`, `range_40d` (or a generalized `range(n)` helper reused across window sizes)
- New config params: `telescope_short_bars` (default 10), `telescope_long_bars` (default 40) — window lengths for the new pair only; the 5/20 pair keeps its existing `structure_short_bars` / `structure_long_bars` params
- Reject reason: `telescope_not_contracting`

---

## `min_bars_required` — no change

All new windows (10d, 40d, persistence lookback of N≈3 extra days on top of existing 20-bar windows, regression window of 10) are smaller than the existing binding constraint (52 bars, driven by `high_50d` read at `iloc[-2]`). `min_bars_required` is a **max across indicators**, not a sum — confirm this stays at **52** and is not inadvertently changed to an additive value during implementation.

---

## Config parameter summary (additions/changes only)

| Parameter | Default | Applies to | Notes |
|---|---|---|---|
| `structure_persistence_days` | 3 | Gates 1 & 2 (shared) | N consecutive days, strict AND |
| `prior_advance_min_spread` | 0.12–0.15 (tentative) | New gate 4 | Calibrate empirically; log e200 variant alongside |
| `telescope_short_bars` | 10 | New gate 5 | Second range pair, short window |
| `telescope_long_bars` | 40 | New gate 5 | Second range pair, long window |

No changes to: `structure_compression_max` (0.35), `down_vol_share_max` (0.40), `pivot_dryup_max` (0.70), `rs_52wk_high_pct` (5), `rs_slope_bars` (10), `vcp_proximity_pct` (5, Strategy C only).

---

## Diagnostic logging (both strategies, all signals regardless of pass/fail)

Add to existing diagnostic payload:
- `ema_spread_100`, `ema_spread_200` (both logged; only 100 gates in this pass)
- `telescope_ratio_5_10`, `telescope_ratio_10_20`, `telescope_ratio_20_40`
- `rs_slope_value` (the regression coefficient, not just pass/fail)

Consistent with existing practice: log these fields on Strategy B signals too, where applicable, to build calibration data without waiting for C/D-specific sample size.

---

## Sequencing note for WF validation

Recommend testing in two rounds rather than all five changes simultaneously, so any expectancy shift can be attributed:

1. **Round 1 (lower-risk, no new gates):** persistence (#1, #2) + RS regression fix (#3)
2. **Round 2 (new gates):** prior advance (#4) + telescoping (#5)

Sweep `structure_persistence_days` across {2, 3, 4} and `prior_advance_min_spread` across a small grid once data is available — check for stability across the neighborhood rather than a single point estimate, given the fragility already observed in this strategy.

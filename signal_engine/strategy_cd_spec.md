# Strategy C & D — Design Spec Addition
## For insertion into `trade_assistant_design.md`

---

## CHANGES SUMMARY

1. **Section 2 — Strategy table**: add Strategy C and D rows
2. **Section 2F — Rejected Strategies**: update VCP row
3. **Section 2H — Intraday**: extend scope from Strategy B only → B, C, and D
4. **Section 2I — Replace** AVWAP placeholder with Strategy C spec
5. **New section 2K**: Strategy D spec
6. **New section 2L**: Shared VCP conditions reference
7. **Functional requirements**: add SE-32 through SE-42

---

## 1. Strategy table (replace existing rows block)

| Strategy | Name | Primary trigger | Confirmation |
|---|---|---|---|
| Strategy A | EMA Pullback | Price pulls back to 21 EMA in an uptrend | MACD histogram turning up |
| Strategy B | Breakout | Price closes above 50-day highest high | MACD line above zero and rising |
| Strategy C | VCP Pre-Breakout | All VCP quality gates true; price within 5% below 50-day highest high | MACD line above zero and rising |
| Strategy D | VCP Breakout | All VCP quality gates true; price closes above 50-day highest high with volume confirmation | MACD line above zero and rising |

> **OR logic:** a signal fires if any active strategy passes. A and B firing simultaneously = elevated conviction annotation. C and D are mutually exclusive on any given bar (C requires price below the pivot; D requires price above it) and cannot both fire simultaneously. A Strategy C position that subsequently sees the breakout fire intraday is handled by the intraday execution path — no new signal is required.

---

## 2. Section 2F — Rejected Strategies (replace VCP row)

Replace:
> | VCP (Minervini) | Volatility contraction detection inherently subjective — defining each cycle programmatically hits the same wall regardless of language. Validated in prior R project. |

With:
> | Full VCP cycle counting (Minervini) | Programmatic identification of successive contraction cycles is inherently subjective. Implemented instead as Strategies C and D: four independent setup-quality gates (structure compression, accumulation character, volume dry-up, RS leadership) that capture VCP quality without requiring cycle detection. |

---

## 3. Section 2H — Intraday title and scope update

Change heading and first decision line from:
> ### H. Intraday Breakout Confirmation (Strategy B only)
> **Decision: scheduled intraday runs at 17:30, 18:30, and 19:30 Belgian time (11:30, 12:30, 13:30 ET), targeting Strategy B only.**

To:
> ### H. Intraday Breakout Confirmation (Strategies B, C, and D)
> **Decision: scheduled intraday runs at 17:30, 18:30, and 19:30 Belgian time (11:30, 12:30, 13:30 ET), targeting Strategies B, C, and D.**

Change the "What each intraday run evaluates" note from Strategy B only to:
> **What each intraday run evaluates (Strategies B, C, and D):**
> Strategy B and D: price condition `current live price > 50-day highest high` evaluated against live feed; volume confirmation extrapolated intraday.
> Strategy C: a ticker that passed all VCP quality gates at EOD but has not yet triggered the price breakout is a valid intraday candidate. The intraday run re-evaluates the price condition (`current live price > 50-day highest high`) and volume confirmation only — VCP quality gates are not re-evaluated intraday (sourced from EOD data). If the breakout fires intraday, the entry executes at the current ask; the existing EOD Strategy C position (if one was placed as a resting limit) is cancelled before the intraday order is placed.

Change codebase note from:
> - `signal_engine`: add `intraday_mode` flag — runs Strategy B only

To:
> - `signal_engine`: add `intraday_mode` flag — runs Strategies B, C, and D; for Strategy C, evaluates price and volume conditions only against live data

---

## 4. Section 2I — Replace AVWAP placeholder (full replacement)

### I. Strategy C — VCP Pre-Breakout

Strategy C targets a pre-breakout entry into a stock that has formed a tight, well-accumulated base and is approaching its 50-day pivot. Entry occurs while price is still *within* the base — below the breakout level — giving a tighter stop distance and more favorable R:R than a post-breakout entry. The breakout itself serves as trade confirmation, not the entry trigger.

**Trigger conditions (all must be true):**

1. **MACD confirmation:** MACD line is above zero and rising
2. **Structure compression:** 5-day price range ÷ 20-day price range ≤ `structure_compression_max` (default 0.35)
3. **Accumulation character:** total volume on down-close days (close < prior close) over the last `down_vol_lookback` bars ÷ total volume over the same window ≤ `down_vol_share_max` (default 0.40)
4. **Volume dry-up near pivot:** average volume over the last `pivot_dryup_bars` bars ÷ `vol_ma_length`-bar volume MA ≤ `pivot_dryup_max` (default 0.70)
5. **RS line leadership:** RS line (close ÷ benchmark close) is within `rs_52wk_high_pct`% of its own 52-week high *and* the `rs_slope_bars`-bar slope of the RS line is ≥ 0
6. **Proximity to pivot:** close is within `vcp_proximity_pct`% below the 50-day highest high (default 5%)

**Freshness / deduplication:** signal is suppressed if a Strategy C or D position is already open in the same ticker, or if a Strategy C signal fired on the immediately prior bar (prevents re-firing while conditions remain continuously true across multiple days — one signal per setup approach, not one per bar).

**Stop placement:** ATR-based, identical to the existing stop architecture. Hard cap applies. Because entry is below the breakout level, the effective stop distance as a percentage of entry is narrower than for an equivalent Strategy D entry.

**Exit:** ATR trailing stop, cost-floor stop, and 28-calendar-day time-based exit — identical to all other strategies. No separate invalidation exit if VCP gates stop being true post-entry; the ATR trail handles deterioration naturally.

**Intraday execution:** a ticker that passed all Strategy C conditions at EOD but has not yet triggered the price breakout is a valid intraday candidate. The intraday runs re-evaluate price and volume confirmation against live data. If the breakout fires intraday, the resting EOD limit order is cancelled and replaced with a marketable limit at the current ask. See section 2H.

**WF simulation note:** Strategy C is fully testable in the WF. The EOD entry (close of the day when all six conditions are met) is the simulated fill price. The intraday breakout confirmation is not simulated — this is a known limitation consistent with Strategy B and D intraday behavior.

**Condition rationale:**

*Structure compression (5-day / 20-day range ratio):* measures whether the final week of the base is geometrically contained within the full base amplitude. The 20-day denominator captures the full consolidation range; the 5-day numerator captures the terminal compression. A ratio of 0.35 means the last five trading days traded within 35% of the prior month's high-to-low span. This is an absolute ratio — it carries the same meaning across all stocks without normalization. Both window lengths are config params (`structure_short_bars` default 5, `structure_long_bars` default 20).

*Accumulation character (down-close volume share):* measures whether the dominant volume activity during the base has been buying or selling, weighted by actual volume magnitude. Uses close vs prior close (not close vs open) to capture distribution days that open flat and drift lower. A threshold of 0.40 acknowledges that sellers are always present in any consolidation; genuinely accumulated bases in liquid large-cap stocks typically show 35–45% down-day volume share. The lookback of 20 bars aligns with the structure compression denominator — both windows describe the same base. Threshold and lookback are config params.

*Volume dry-up near pivot (5-bar avg vol vs 50-bar vol MA):* the final stage of a VCP typically sees volume dry up as supply is exhausted and sellers go quiet. A 5-bar window (one trading week) is the minimum meaningful EOD lookback. The 50-bar volume MA provides a stable baseline insensitive to recent volume events. Requiring the ratio to be ≤ 0.70 means the last week's average volume must be meaningfully below average, not merely flat. Window and threshold are config params.

*RS line leadership (proximity + slope):* two-part condition. Proximity (within `rs_52wk_high_pct`% of RS 52-week high) ensures the stock has been outperforming the market recently. Slope (10-bar slope ≥ 0) ensures the RS line is not actively declining during the base — a declining RS line during a price consolidation signals distribution, not accumulation. The slope check is the differentiating addition vs Strategy B's RS filter. Both params are config-tunable.

*Proximity to pivot (within `vcp_proximity_pct`% below 50-day high):* ensures entry is near the base top, not in the middle of a long consolidation. Prevents entering 15% below a pivot that may not trigger for weeks. Default 5% means price must be in the upper portion of the base at scan time.

**Config parameters (all in `signal_engine` section of `config.yaml`):**

| Parameter | Default | Description |
|---|---|---|
| `structure_short_bars` | 5 | Numerator window for structure compression ratio |
| `structure_long_bars` | 20 | Denominator window for structure compression ratio |
| `structure_compression_max` | 0.35 | Maximum ratio to pass (tighter = stricter) |
| `down_vol_lookback` | 20 | Lookback bars for accumulation character calculation |
| `down_vol_share_max` | 0.40 | Maximum down-close volume share to pass |
| `pivot_dryup_bars` | 5 | Recent bars for dry-up average |
| `vol_ma_length` | 50 | Baseline volume MA length for dry-up ratio |
| `pivot_dryup_max` | 0.70 | Maximum dry-up ratio to pass |
| `rs_52wk_high_pct` | 5 | Shared with Strategy B — RS proximity threshold |
| `rs_slope_bars` | 10 | Lookback for RS line slope calculation |
| `vcp_proximity_pct` | 5 | Max % below 50-day high for Strategy C entry |

---

## 5. New section 2K — Strategy D: VCP Breakout

### K. Strategy D — VCP Breakout

Strategy D applies the same four VCP quality gates as Strategy C but enters on confirmed breakout — price closes above the 50-day highest high on above-average volume. It is the volume-confirmed post-breakout variant: higher entry confirmation at the cost of a wider stop distance relative to entry. Strategy D is to Strategy B what Strategy C is to a resting limit: a higher-quality version of the same trade.

**Trigger conditions (all must be true):**

1. **Breakout:** price closes above the highest high of the prior 50 trading days
2. **MACD confirmation:** MACD line is above zero and rising
3. **Volume confirmation (EOD):** prior day's volume ≥ 1.5× the 20-day average volume — identical to Strategy B's volume gate
4. **Structure compression:** identical to Strategy C condition 2
5. **Accumulation character:** identical to Strategy C condition 3
6. **Volume dry-up near pivot:** identical to Strategy C condition 4, evaluated on bars *preceding* the breakout bar (the breakout bar itself is expected to have high volume — the dry-up applies to the days immediately before it)
7. **RS line leadership:** identical to Strategy C condition 5

**Freshness check:** the 50-day high must not have been breached on the immediately prior bar (D-2) — identical to Strategy B. A breakout that has already been extended for one or more days is a stale signal.

**Stop placement, exit, intraday execution:** identical to Strategy B. The intraday runs evaluate Strategy D candidates using live price and volume confirmation.

**Relationship to Strategy B and Strategy C:**

Every Strategy D signal is also a Strategy B signal (same breakout trigger, stricter gate). Not every Strategy B signal is a Strategy D signal. Strategy C and D are mutually exclusive on any given bar. A stock that generated a Strategy C signal and then breaks out does not re-fire as a Strategy D signal if a Strategy C position is already open — the open position check in the Risk Layer suppresses it.

**Config parameters:** Strategy D shares all VCP gate parameters with Strategy C. No additional parameters required. The EOD volume multiplier (1.5×) and `vol_ma_length` (50) are shared with Strategy B.

---

## 6. New section 2L — Shared VCP Conditions Reference

### L. VCP Setup-Quality Gates — Shared Reference

Strategies C and D share four setup-quality conditions. This section is the single authoritative definition. Strategy implementations reference this section; they do not redefine the conditions.

**Gate 1 — Structure Compression**

```
range_5d  = highest_high(last structure_short_bars) - lowest_low(last structure_short_bars)
range_20d = highest_high(last structure_long_bars)  - lowest_low(last structure_long_bars)
structure_compression = range_5d / range_20d
PASS if structure_compression <= structure_compression_max
Reject reason: strategy_c:structure_too_wide / strategy_d:structure_too_wide
```

**Gate 2 — Accumulation Character**

```
For each bar in last down_vol_lookback bars:
    if close < close[1]: add volume to down_vol_sum
total_vol = sum of volume over same window
down_vol_share = down_vol_sum / total_vol
PASS if down_vol_share <= down_vol_share_max
Reject reason: strategy_c:distribution_detected / strategy_d:distribution_detected
```

Note: uses `close < close[1]` (down vs prior close), not `close < open` (down bar).

**Gate 3 — Volume Dry-Up Near Pivot**

```
recent_vol_avg = mean(volume, last pivot_dryup_bars)
vol_ma         = sma(volume, vol_ma_length)
dryup_ratio    = recent_vol_avg / vol_ma
PASS if dryup_ratio <= pivot_dryup_max
Reject reason: strategy_c:no_volume_dryup / strategy_d:no_volume_dryup
```

For Strategy D: `pivot_dryup_bars` is evaluated on bars [1..pivot_dryup_bars+1] (excluding the breakout bar itself, which is expected to have elevated volume).

**Gate 4 — RS Line Leadership**

```
rs_line        = close / benchmark_close          # benchmark = ^GSPC
rs_52wk_high   = highest(rs_line, 252)
rs_proximity   = (rs_52wk_high - rs_line) / rs_52wk_high
rs_slope       = slope(rs_line, rs_slope_bars)    # linear regression slope or simple rise/run
PASS if rs_proximity <= rs_52wk_high_pct/100 AND rs_slope >= 0
Reject reason: strategy_c:rs_line_weak / strategy_d:rs_line_weak
```

**Diagnostic payload fields (included in every C and D signal regardless of gate outcome):**

`structure_compression_ratio`, `down_vol_share`, `pivot_dryup_ratio`, `rs_proximity_pct`, `rs_slope_10` — logged to `wf_signals` to enable post-hoc threshold calibration.

These fields are also logged on every **Strategy B** signal (even when Strategy B fires independently of C/D) to build a distribution of gate values on known-outcome trades. This provides the calibration dataset for threshold tuning without waiting for Strategy C/D-specific data.

---

## 7. Functional Requirements additions (append after SE-31)

| ID | Component | Requirement | Priority |
|---|---|---|---|
| SE-32 | Signal Engine | Implement Strategy C: VCP Pre-Breakout — MACD line above zero and rising; all four VCP quality gates pass (SE-37); close within `vcp_proximity_pct`% below 50-day highest high; suppress if Strategy C or D position already open in ticker or if Strategy C fired on prior bar | Must |
| SE-33 | Signal Engine | Implement Strategy D: VCP Breakout — price closes above 50-day highest high; MACD line above zero and rising; prior-day volume ≥ 1.5× 20-day avg volume; all four VCP quality gates pass (SE-37); freshness check identical to Strategy B | Must |
| SE-34 | Signal Engine | Strategy C and D follow the two-phase architecture (SE-29, SE-30): declare `required_indicators` covering all VCP gate inputs; `evaluate(df, indicators)` receives pre-sliced data; no indicator computation inside `evaluate()` | Must |
| SE-35 | Signal Engine | Register all new indicators required by Strategies C and D in the `indicators.py` REGISTRY: `structure_compression`, `down_vol_share`, `pivot_dryup_ratio`, `rs_slope` — each as a pure callable returning a Series; Strategy C and D reference these by canonical name in `required_indicators` | Must |
| SE-36 | Signal Engine | Add Strategy C and D to `_STRATEGY_MODULES` in `engine.py`; update `config.yaml` default `active_strategies` to `[strategy_a, strategy_b, strategy_c, strategy_d]`; `--strategies` CLI flag already supports comma-separated list (WF-35) | Must |
| SE-37 | Signal Engine | Implement the four shared VCP setup-quality gates as defined in section 2L; gates are evaluated identically in Strategy C and D; all gate config params read from `signal_engine` section of `config.yaml` (see section 2I config table) | Must |
| SE-38 | Signal Engine | Include diagnostic payload fields on every Strategy C and D signal: `structure_compression_ratio`, `down_vol_share`, `pivot_dryup_ratio`, `rs_proximity_pct`, `rs_slope_10` — stored in `wf_signals` and live signal log | Must |
| SE-39 | Signal Engine | Include the same five diagnostic fields (SE-38) on every Strategy B signal regardless of whether Strategy C or D also fires — enables calibration of VCP gate thresholds against known Strategy B trade outcomes | Must |
| SE-40 | Signal Engine | Extend intraday mode (section 2H) to cover Strategies B, C, and D; for Strategy C intraday: re-evaluate price condition and volume confirmation against live data only; VCP quality gates are sourced from EOD prepared data and not re-evaluated intraday | Must |
| SE-41 | Signal Engine | Strategy C intraday: if breakout fires intraday on a ticker with an open Strategy C resting limit order, cancel the resting limit and place a marketable limit at current ask; log the substitution with `run_type: intraday` and original `strategy_c` signal reference | Must |
| SE-42 | Signal Engine | Update SE-15 scope: intraday runs target Strategies B, C, and D (not Strategy B only) | Must |


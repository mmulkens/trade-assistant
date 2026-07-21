# ---------------------------------------------------------------------------
# strategy_c.py — VCP Pre-Breakout Strategy
#
# Entry below the breakout pivot in a stock that has formed a tight,
# well-accumulated base and is approaching its 50-day highest high.
# All four VCP setup-quality gates must pass before the signal fires.
#
# All conditions are AND-logic: every check must pass for the strategy to fire.
# ---------------------------------------------------------------------------

import pandas as pd

from . import indicators as ind


class StrategyC:
    """VCP Pre-Breakout strategy.

    Setup in plain English:
        The stock is in a confirmed uptrend (EMA chain aligned — enforced by the
        engine before evaluate() is called) and has been forming a tight base:
        the final week's price range is a small fraction of the full consolidation
        range (structure compression), most of the base's volume occurred on
        up-close days (accumulation character), and volume has dried up in recent
        days as supply is exhausted (pivot dry-up).  The RS line is at or near a
        52-week high and rising, confirming the stock has been outperforming the
        market throughout the base.  MACD is above zero and rising.  Price is
        within 5% below the 50-day pivot — close enough to the breakout level
        that the setup is mature.

        Entry occurs while price is still inside the base.  This gives a tighter
        stop distance (placed at the structural swing low, below the base) and a
        more favourable R:R than a post-breakout entry (Strategy D or B).

    Why pre-breakout?
        A confirmed, high-quality base approaching its pivot is a predictive
        signal in its own right.  Entering before the crowd piles in at the
        breakout gives better fills, tighter stops, and a larger potential gain
        between entry and a conservative 2R target.

    Deduplication note:
        The Risk Layer suppresses entries when a position is already open in the
        same ticker.  The "fired on prior bar" suppression (one signal per setup
        approach, not one per bar while conditions remain true) requires cross-day
        engine state and is not yet implemented — see SE-32.
    """

    # Indicators the engine must pre-compute and pass to evaluate().
    # rs_line is mandatory (benchmark_df required by prepare()).
    required_indicators: list[str] = [
        "ema_21", "ema_50", "ema_100", "ema_200",
        "macd_line",
        "atr_14",
        "high_50d",
        "structure_compression",
        "down_vol_share",
        "pivot_dryup_ratio",
        "telescope_ratio_5_10",
        "telescope_ratio_10_20",
        "telescope_ratio_20_40",
        "rs_line",
    ]

    # Pre-breakout entries inside a base require the same regime quality as
    # post-breakout entries.  Entering a tight base during a relief rally risks
    # the base failing (resolving downward) rather than breaking out.
    accepted_regimes: frozenset[str] = frozenset({"strong_bull"})

    def __init__(self, config: dict) -> None:
        se = config["signal_engine"]
        # VCP gate thresholds
        self._compression_max: float  = se.get("structure_compression_max", 0.35)
        self._down_vol_max: float     = se.get("down_vol_share_max", 0.40)
        self._dryup_max: float        = se.get("pivot_dryup_max", 0.70)
        # Persistence: structure & accumulation gates must hold on every one of
        # the last N consecutive bars (strict AND), not just the latest bar.
        self._persistence_days: int   = se.get("structure_persistence_days", 3)
        # Prior-advance gate: minimum e21-vs-e100 EMA spread — the base must
        # follow a real, relatively recent advance, not a slow multi-month grind.
        self._prior_advance_min: float = se.get("prior_advance_min_spread", 0.12)
        # RS line leadership thresholds (shared with Strategy B)
        self._rs_high_pct: float      = se.get("rs_52wk_high_pct", 5.0)
        self._rs_slope_bars: int      = se.get("rs_slope_bars", 10)
        # Proximity to pivot
        self._proximity_pct: float    = se.get("vcp_proximity_pct", 5.0)

    @property
    def min_bars_required(self) -> int:
        """Minimum bars needed before this strategy can produce a valid result.

        Dominated by:
          - high_50d.iloc[-2]: rolling(50) + 2 lookback positions = 52 bars
          - pivot_dryup_ratio: rolling(50) baseline = 50 bars
          - rs_slope: rs_slope_bars regression window (default 10)

        The refinement gates all fit inside this bound: telescoping needs
        rolling(40); persistence adds only N−1 (default 2) bars to the existing
        20-bar structure/accumulation windows.  This is a max across indicators,
        not a sum, so the binding constraint stays 52.
        """
        return 52

    def evaluate(
        self,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
    ) -> tuple[bool, str]:
        """Evaluate the VCP Pre-Breakout setup on the most recent bar.

        Returns (True, '') if all conditions pass.
        Returns (False, reason_code) at the first failing condition.

        df and indicators are both pre-sliced to the scan date by the engine.
        Do not compute indicators here — use what was passed in.
        """
        if len(df) < self.min_bars_required:
            return False, "strategy_c:insufficient_data"

        e21  = float(indicators["ema_21"].iloc[-1])
        e50  = float(indicators["ema_50"].iloc[-1])
        e100 = float(indicators["ema_100"].iloc[-1])
        e200 = float(indicators["ema_200"].iloc[-1])
        if not (e21 > e50 > e100 > e200):
            return False, "strategy_c:ema_chain_not_aligned"

        # ---------------------------------------------------------------
        # Condition — Prior advance (VCP Gate 5)
        #
        # The EMA chain confirms an uptrend but does not distinguish a genuine
        # sharp advance ("ran 60% in 10 weeks, now pausing") from a slow grind
        # ("drifted up 8% over 10 months"); both pass the chain and the RS
        # proximity check.  VCP theory requires the base to follow a real,
        # relatively recent advance.  We require the e21-vs-e100 spread above a
        # threshold — e100 (not e200) is deliberately recency-sensitive, so an
        # advance that finished the better part of a year ago and has since gone
        # stale no longer qualifies.  The e200 variant is logged (engine
        # diagnostics) but does not gate in this pass.
        # ---------------------------------------------------------------
        if e100 <= 0:
            return False, "strategy_c:prior_advance_nan"
        ema_spread = (e21 - e100) / e100
        if ema_spread < self._prior_advance_min:
            return False, f"strategy_c:prior_advance_insufficient_{round(ema_spread, 4)}"

        # ---------------------------------------------------------------
        # Condition 1 — MACD line above zero and rising
        #
        # Confirms the broad trend is positive and accelerating behind the
        # base formation.  Same check as Strategy B — a tight base with a
        # falling MACD is a distribution pattern, not an accumulation base.
        # ---------------------------------------------------------------
        macd_line = indicators["macd_line"]
        if len(macd_line) < 2:
            return False, "strategy_c:insufficient_macd_bars"

        ml_today     = float(macd_line.iloc[-1])
        ml_yesterday = float(macd_line.iloc[-2])

        if ml_today <= 0:
            return False, "strategy_c:macd_line_below_zero"
        if ml_today <= ml_yesterday:
            return False, "strategy_c:macd_line_not_rising"

        # ---------------------------------------------------------------
        # Condition 2 — Structure compression, with persistence (VCP Gate 1)
        #
        # 5-day price range / 20-day price range must be below the threshold.
        # Measures whether the terminal squeeze is geometrically contained
        # within the full consolidation amplitude.  A ratio of 0.35 means the
        # last five trading days traded within 35% of the prior month's range.
        #
        # Persistence: the ratio must be at or below the threshold on EVERY one
        # of the last N consecutive bars (strict AND — not an average).  A ticker
        # that crossed the threshold for the first time yesterday is no longer
        # treated identically to one that has been genuinely compressing for
        # weeks; this is the primary defence against boundary-sitting fragility.
        # ---------------------------------------------------------------
        sc_series = indicators.get("structure_compression")
        if sc_series is None or len(sc_series) < self._persistence_days:
            return False, "strategy_c:structure_data_missing"

        sc_window = sc_series.iloc[-self._persistence_days:]
        if sc_window.isna().any():
            return False, "strategy_c:structure_nan"
        if (sc_window > self._compression_max).any():
            worst = round(float(sc_window.max()), 3)
            return False, f"strategy_c:structure_too_wide_{worst}"

        # ---------------------------------------------------------------
        # Condition 3 — Telescoping contraction (VCP Gate 5)
        #
        # A proper VCP contracts progressively — each contraction tighter than
        # the last — not merely a single tight terminal ratio.  Using a second,
        # longer-horizon range pair (10/40 alongside the existing 5/20), require
        # the adjacent-scale ratios to shrink monotonically as the window narrows.
        # This answers a different question from Condition 2 (did it tighten in
        # the right *shape*, vs. is it tight *enough*), so both gates are kept.
        # Evaluated on the current bar — for Strategy C the latest bar is part of
        # the base, not a breakout.
        # ---------------------------------------------------------------
        t1 = indicators.get("telescope_ratio_5_10")
        t2 = indicators.get("telescope_ratio_10_20")
        t3 = indicators.get("telescope_ratio_20_40")
        if t1 is None or t2 is None or t3 is None or min(len(t1), len(t2), len(t3)) < 1:
            return False, "strategy_c:telescope_data_missing"

        r_5_10  = float(t1.iloc[-1])
        r_10_20 = float(t2.iloc[-1])
        r_20_40 = float(t3.iloc[-1])
        if pd.isna(r_5_10) or pd.isna(r_10_20) or pd.isna(r_20_40):
            return False, "strategy_c:telescope_nan"
        if not (r_5_10 <= r_10_20 <= r_20_40):
            return False, "strategy_c:telescope_not_contracting"

        # ---------------------------------------------------------------
        # Condition 4 — Accumulation character, with persistence (VCP Gate 2)
        #
        # Volume-weighted fraction on down-close days over the last 20 bars
        # must be below the threshold (default 0.40).  Uses close vs prior
        # close — not close vs open — to correctly classify distribution days
        # that open flat and drift lower without a down-open.
        #
        # Same N-bar persistence as Condition 2 (shared structure_persistence_days).
        # The 20-bar rolling window is already smoother day-to-day than the 5-bar
        # structure ratio, so persistence has a smaller marginal effect here.
        # ---------------------------------------------------------------
        dvs_series = indicators.get("down_vol_share")
        if dvs_series is None or len(dvs_series) < self._persistence_days:
            return False, "strategy_c:vol_share_data_missing"

        dvs_window = dvs_series.iloc[-self._persistence_days:]
        if dvs_window.isna().any():
            return False, "strategy_c:vol_share_nan"
        if (dvs_window > self._down_vol_max).any():
            worst = round(float(dvs_window.max()), 3)
            return False, f"strategy_c:distribution_detected_{worst}"

        # ---------------------------------------------------------------
        # Condition 5 — Volume dry-up near pivot (VCP Gate 3)
        #
        # 5-bar avg volume / 50-bar avg volume must be below the threshold
        # (default 0.70).  Supply has been absorbed; sellers are quiet.
        # The 50-bar baseline is insensitive to recent volume events.
        # ---------------------------------------------------------------
        pdr_series = indicators.get("pivot_dryup_ratio")
        if pdr_series is None or len(pdr_series) < 1:
            return False, "strategy_c:dryup_data_missing"

        pdr_val = float(pdr_series.iloc[-1])
        if pd.isna(pdr_val):
            return False, "strategy_c:dryup_nan"
        if pdr_val > self._dryup_max:
            return False, f"strategy_c:no_volume_dryup_{round(pdr_val, 3)}"

        # ---------------------------------------------------------------
        # Condition 6 — RS line leadership (VCP Gate 4)
        #
        # Two-part check:
        #   Proximity: RS line must be within rs_52wk_high_pct% of its own
        #              52-week high — stock has been outperforming the market.
        #   Slope:     RS line must not be actively declining during the base.
        #              The slope is the least-squares coefficient over the full
        #              rs_slope_bars window (not a two-point today-vs-N-ago diff,
        #              which flipped on a single noisy print at either endpoint);
        #              it must be >= 0.  A declining RS during consolidation
        #              signals distribution and differentiates this gate from
        #              Strategy B's proximity-only RS filter.
        # ---------------------------------------------------------------
        rs_series = indicators.get("rs_line")
        if rs_series is None or len(rs_series) < self._rs_slope_bars + 1:
            return False, "strategy_c:rs_line_missing"

        rs_today = float(rs_series.iloc[-1])
        if pd.isna(rs_today):
            return False, "strategy_c:rs_line_nan"

        bars_for_52wk = min(252, len(rs_series))
        rs_52wk_high  = float(rs_series.iloc[-bars_for_52wk:].max())
        threshold     = rs_52wk_high * (1 - self._rs_high_pct / 100)
        if rs_today < threshold:
            pct_below = round((rs_52wk_high - rs_today) / rs_52wk_high * 100, 1)
            return False, f"strategy_c:rs_line_weak_{pct_below}pct_below_peak"

        # Slope via linear regression over the rs_slope_bars window; < 0 = declining
        rs_slope = ind.linreg_slope(rs_series.iloc[-self._rs_slope_bars:].to_numpy())
        if pd.isna(rs_slope) or rs_slope < 0:
            return False, "strategy_c:rs_slope_negative"

        # ---------------------------------------------------------------
        # Condition 7 — Proximity to pivot
        #
        # Price must be below the 50-day highest high (that's the pivot for
        # Strategy D / Strategy B) but within vcp_proximity_pct% of it.
        # Prevents entering in the middle of a long consolidation far from
        # the breakout level, where it might take weeks before the setup
        # resolves — or resolves to the downside.
        # ---------------------------------------------------------------
        high_50d   = indicators["high_50d"]
        pivot      = float(high_50d.iloc[-2])   # 50d high as of yesterday
        close      = float(df["close"].iloc[-1])

        if close >= pivot:
            # Price is already at or above the pivot — Strategy D territory
            return False, "strategy_c:price_at_or_above_pivot"

        lower_bound = pivot * (1 - self._proximity_pct / 100)
        if close < lower_bound:
            pct_away = round((pivot - close) / pivot * 100, 1)
            return False, f"strategy_c:price_too_far_from_pivot_{pct_away}pct"

        return True, ""

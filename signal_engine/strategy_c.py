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
          - rs_slope: rs_slope_bars lookback (default 10)
        """
        return 52

    def evaluate(
        self,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
    ) -> tuple[bool, str]:
        """Evaluate the VCP Pre-Breakout setup on the most recent bar.

        Returns (True, '') if all six conditions pass.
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
        # Condition 2 — Structure compression (VCP Gate 1)
        #
        # 5-day price range / 20-day price range must be below the threshold.
        # Measures whether the terminal squeeze is geometrically contained
        # within the full consolidation amplitude.  A ratio of 0.35 means the
        # last five trading days traded within 35% of the prior month's range.
        # ---------------------------------------------------------------
        sc_series = indicators.get("structure_compression")
        if sc_series is None or len(sc_series) < 1:
            return False, "strategy_c:structure_data_missing"

        sc_val = float(sc_series.iloc[-1])
        if pd.isna(sc_val):
            return False, "strategy_c:structure_nan"
        if sc_val > self._compression_max:
            return False, f"strategy_c:structure_too_wide_{round(sc_val, 3)}"

        # ---------------------------------------------------------------
        # Condition 3 — Accumulation character (VCP Gate 2)
        #
        # Volume-weighted fraction on down-close days over the last 20 bars
        # must be below the threshold (default 0.40).  Uses close vs prior
        # close — not close vs open — to correctly classify distribution days
        # that open flat and drift lower without a down-open.
        # ---------------------------------------------------------------
        dvs_series = indicators.get("down_vol_share")
        if dvs_series is None or len(dvs_series) < 1:
            return False, "strategy_c:vol_share_data_missing"

        dvs_val = float(dvs_series.iloc[-1])
        if pd.isna(dvs_val):
            return False, "strategy_c:vol_share_nan"
        if dvs_val > self._down_vol_max:
            return False, f"strategy_c:distribution_detected_{round(dvs_val, 3)}"

        # ---------------------------------------------------------------
        # Condition 4 — Volume dry-up near pivot (VCP Gate 3)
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
        # Condition 5 — RS line leadership (VCP Gate 4)
        #
        # Two-part check:
        #   Proximity: RS line must be within rs_52wk_high_pct% of its own
        #              52-week high — stock has been outperforming the market.
        #   Slope:     RS line must not be actively declining during the base
        #              (rs_slope_bars-bar simple slope >= 0).  A declining RS
        #              during consolidation signals distribution and
        #              differentiates this gate from Strategy B's proximity-only
        #              RS filter.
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

        # Slope: value N bars ago vs today; negative slope = RS declining
        rs_n_bars_ago = float(rs_series.iloc[-(self._rs_slope_bars + 1)])
        if pd.isna(rs_n_bars_ago) or rs_today < rs_n_bars_ago:
            return False, "strategy_c:rs_slope_negative"

        # ---------------------------------------------------------------
        # Condition 6 — Proximity to pivot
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

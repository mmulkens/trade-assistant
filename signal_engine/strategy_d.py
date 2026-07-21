# ---------------------------------------------------------------------------
# strategy_d.py — VCP Breakout Strategy
#
# Volume-confirmed post-breakout entry with all four VCP setup-quality gates.
# Strategy D is to Strategy B what Strategy C is to a resting limit: a
# higher-quality version of the same breakout trade.
#
# Every Strategy D signal is also a Strategy B signal (same breakout trigger,
# stricter gate).  Not every Strategy B signal is a Strategy D signal.
#
# MACD is intentionally absent from Strategy D.  Empirical testing showed it
# adds no signal quality (removing it changed expectancy by < 0.04R across
# 4 experiments) while blocking valid breakouts where MACD lags the price
# expansion.  The four VCP gates already screen for momentum quality through
# the RS slope and accumulation character conditions.
#
# All conditions are AND-logic: every check must pass for the strategy to fire.
# ---------------------------------------------------------------------------

import pandas as pd

from . import indicators as ind


class StrategyD:
    """VCP Breakout strategy.

    Setup in plain English:
        The stock satisfies all the conditions for a Strategy B breakout —
        price closes above the 50-day highest high on above-average volume,
        with MACD line positive and rising — but additionally passes all four
        VCP setup-quality gates.  The base preceding the breakout was tight
        (structure compression), showed accumulation character (down-close volume
        share low), dried up in volume as it approached the pivot, and the RS
        line was at or near a new high and not declining.

        This is the same entry as Strategy B but with a higher-quality bar
        applied before the signal fires.  The stop and target geometry are
        identical to Strategy B.

    Relationship to Strategy B and C:
        - D fires ⟹ B also fires (same price/volume trigger; stricter gates)
        - C and D are mutually exclusive on any given bar (C: price below pivot;
          D: price above pivot)
        - A Strategy C position that subsequently sees D fire intraday: the
          intraday execution path handles this; no new EOD signal is needed
    """

    # Indicators the engine must pre-compute and pass to evaluate().
    # Shares all VCP gate indicators with Strategy C.
    # vol_20d_avg is required for the volume confirmation on the breakout bar.
    # macd_line is intentionally excluded — see module docstring.
    required_indicators: list[str] = [
        "ema_21", "ema_50", "ema_100", "ema_200",
        "atr_14",
        "high_50d",
        "vol_20d_avg",
        "structure_compression",
        "down_vol_share",
        "pivot_dryup_ratio",
        "telescope_ratio_5_10",
        "telescope_ratio_10_20",
        "telescope_ratio_20_40",
        "rs_line",
    ]

    # VCP breakouts require a strong bull regime — the same logic as Strategy B.
    # The four VCP gates already filter for setup quality at the stock level;
    # the regime check filters for market-level quality.
    accepted_regimes: frozenset[str] = frozenset({"strong_bull"})

    def __init__(self, config: dict) -> None:
        se = config["signal_engine"]
        # Breakout / volume params
        self._breakout_period: int    = se["breakout_period"]
        self._volume_multiplier: float = se.get("breakout_volume_multiplier", 1.5)
        # VCP gate thresholds (shared with Strategy C)
        self._compression_max: float  = se.get("structure_compression_max", 0.35)
        self._down_vol_max: float     = se.get("down_vol_share_max", 0.40)
        self._dryup_max: float        = se.get("pivot_dryup_max", 0.70)
        # Persistence: structure & accumulation gates must hold on every one of
        # the last N consecutive bars (strict AND), not just a single bar.
        self._persistence_days: int   = se.get("structure_persistence_days", 3)
        # Prior-advance gate: minimum e21-vs-e100 EMA spread (see Strategy C).
        self._prior_advance_min: float = se.get("prior_advance_min_spread", 0.12)
        # RS line leadership thresholds (shared with Strategy B and C)
        self._rs_high_pct: float      = se.get("rs_52wk_high_pct", 5.0)
        self._rs_slope_bars: int      = se.get("rs_slope_bars", 10)

    @property
    def min_bars_required(self) -> int:
        """Minimum bars needed before this strategy can produce a valid result.

        Dominated by:
          - high_50d.iloc[-3]: rolling(50) + 3 lookback positions = 53 bars
            (breakout check uses iloc[-2]; freshness check uses iloc[-3])
          - pivot_dryup_ratio: rolling(50) baseline = 50 bars

        The refinement gates all fit inside this bound: telescoping reads
        rolling(40) at iloc[-2] (needs 41 bars); persistence adds only N−1
        (default 2) bars to the existing 20-bar windows.  This is a max across
        indicators, not a sum, so the binding constraint stays 53.
        """
        return 53

    def evaluate(
        self,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
    ) -> tuple[bool, str]:
        """Evaluate the VCP Breakout setup on the most recent bar.

        Returns (True, '') if all conditions pass.
        Returns (False, reason_code) at the first failing condition.

        df and indicators are both pre-sliced to the scan date by the engine.
        Do not compute indicators here — use what was passed in.
        """
        if len(df) < self.min_bars_required:
            return False, "strategy_d:insufficient_data"

        e21  = float(indicators["ema_21"].iloc[-1])
        e50  = float(indicators["ema_50"].iloc[-1])
        e100 = float(indicators["ema_100"].iloc[-1])
        e200 = float(indicators["ema_200"].iloc[-1])
        if not (e21 > e50 > e100 > e200):
            return False, "strategy_d:ema_chain_not_aligned"

        # ---------------------------------------------------------------
        # Prior advance (VCP Gate 5) — see Strategy C for the rationale.
        #
        # Require the e21-vs-e100 spread above a threshold so the breakout
        # follows a real, relatively recent advance rather than a slow grind.
        # Evaluated on the current EMAs (iloc[-1]), consistent with the EMA
        # chain check above; the e200 variant is logged (engine) but log-only.
        # ---------------------------------------------------------------
        if e100 <= 0:
            return False, "strategy_d:prior_advance_nan"
        ema_spread = (e21 - e100) / e100
        if ema_spread < self._prior_advance_min:
            return False, f"strategy_d:prior_advance_insufficient_{round(ema_spread, 4)}"

        close = float(df["close"].iloc[-1])

        # ---------------------------------------------------------------
        # Condition 1 — Fresh breakout above 50-day high
        #
        # Identical to Strategy B's breakout and freshness checks.
        # high_50d.iloc[-2] = 50d highest high as of yesterday (D-1).
        # high_50d.iloc[-3] = 50d highest high as of the day before that.
        # Freshness: yesterday's close must NOT have already exceeded the
        # prior 50-day high — prevents signalling on day 2+ of an existing
        # breakout where the entry and stop geometry have deteriorated.
        # ---------------------------------------------------------------
        high_50d          = indicators["high_50d"]
        prior_high_today  = float(high_50d.iloc[-2])   # 50d high as of yesterday
        if close <= prior_high_today:
            return False, "strategy_d:no_50d_breakout"

        prior_high_yesterday = float(high_50d.iloc[-3])  # 50d high as of D-2
        close_yesterday      = float(df["close"].iloc[-2])
        if close_yesterday > prior_high_yesterday:
            return False, "strategy_d:stale_breakout"

        # ---------------------------------------------------------------
        # Condition 2 — Volume confirmation on breakout bar
        #
        # Breakout bar volume must be >= volume_multiplier× (default 1.5×)
        # the 20-day average volume — identical to Strategy B.
        # ---------------------------------------------------------------
        avg_volume   = float(indicators["vol_20d_avg"].iloc[-1])
        today_volume = float(df["volume"].iloc[-1])

        if avg_volume > 0 and today_volume < self._volume_multiplier * avg_volume:
            ratio = round(today_volume / avg_volume, 2)
            return False, f"strategy_d:low_volume_{ratio}x"

        # ---------------------------------------------------------------
        # Condition 3 — Structure compression, with persistence (VCP Gate 1)
        #
        # Uses iloc[-2] to exclude the breakout bar itself, matching the
        # dry-up gate (Condition 6).  The VCP gates describe the tightness of
        # the base *preceding* the breakout; the explosive breakout bar expands
        # the short-window range and would inflate the compression ratio, so it
        # is excluded from both volatility gates for consistency.
        #
        # Persistence: the ratio must hold on every one of the N consecutive
        # bars ending at D-1 (strict AND) — the window is sc[-(N+1):-1], i.e. N
        # bars up to and including the last pre-breakout bar.
        # ---------------------------------------------------------------
        sc_series = indicators.get("structure_compression")
        if sc_series is None or len(sc_series) < self._persistence_days + 1:
            return False, "strategy_d:structure_data_missing"

        sc_window = sc_series.iloc[-(self._persistence_days + 1):-1]   # exclude breakout bar
        if sc_window.isna().any():
            return False, "strategy_d:structure_nan"
        if (sc_window > self._compression_max).any():
            worst = round(float(sc_window.max()), 3)
            return False, f"strategy_d:structure_too_wide_{worst}"

        # ---------------------------------------------------------------
        # Condition 4 — Telescoping contraction (VCP Gate 5)
        #
        # Same progressive-contraction check as Strategy C, evaluated as of D-1
        # (iloc[-2]) so the explosive breakout bar — which expands the shortest
        # ranges — does not distort the ratio ordering.  Consistent with the
        # structure and dry-up gates, which also exclude the breakout bar.
        # ---------------------------------------------------------------
        t1 = indicators.get("telescope_ratio_5_10")
        t2 = indicators.get("telescope_ratio_10_20")
        t3 = indicators.get("telescope_ratio_20_40")
        if t1 is None or t2 is None or t3 is None or min(len(t1), len(t2), len(t3)) < 2:
            return False, "strategy_d:telescope_data_missing"

        r_5_10  = float(t1.iloc[-2])   # exclude breakout bar
        r_10_20 = float(t2.iloc[-2])
        r_20_40 = float(t3.iloc[-2])
        if pd.isna(r_5_10) or pd.isna(r_10_20) or pd.isna(r_20_40):
            return False, "strategy_d:telescope_nan"
        if not (r_5_10 <= r_10_20 <= r_20_40):
            return False, "strategy_d:telescope_not_contracting"

        # ---------------------------------------------------------------
        # Condition 5 — Accumulation character, with persistence (VCP Gate 2)
        #
        # Same N-bar persistence as Strategy C, but anchored at the current bar
        # (iloc[-1], window dvs[-N:]) — Strategy D reads accumulation through the
        # breakout bar, unlike the structure/dry-up gates.  This preserves the
        # strategy's existing single-bar anchor for this gate.
        # ---------------------------------------------------------------
        dvs_series = indicators.get("down_vol_share")
        if dvs_series is None or len(dvs_series) < self._persistence_days:
            return False, "strategy_d:vol_share_data_missing"

        dvs_window = dvs_series.iloc[-self._persistence_days:]
        if dvs_window.isna().any():
            return False, "strategy_d:vol_share_nan"
        if (dvs_window > self._down_vol_max).any():
            worst = round(float(dvs_window.max()), 3)
            return False, f"strategy_d:distribution_detected_{worst}"

        # ---------------------------------------------------------------
        # Condition 6 — Volume dry-up near pivot (VCP Gate 3)
        #
        # Uses iloc[-2] instead of iloc[-1] to exclude the breakout bar
        # itself, which is expected to have elevated volume — the dry-up
        # must have occurred in the days immediately before the breakout.
        # ---------------------------------------------------------------
        pdr_series = indicators.get("pivot_dryup_ratio")
        if pdr_series is None or len(pdr_series) < 2:
            return False, "strategy_d:dryup_data_missing"

        pdr_val = float(pdr_series.iloc[-2])   # exclude breakout bar
        if pd.isna(pdr_val):
            return False, "strategy_d:dryup_nan"
        if pdr_val > self._dryup_max:
            return False, f"strategy_d:no_volume_dryup_{round(pdr_val, 3)}"

        # ---------------------------------------------------------------
        # Condition 7 — RS line leadership (VCP Gate 4)
        #
        # Evaluated as of D-1 (the breakout bar excluded), matching the other
        # base-quality gates above.  Leadership must be established *before* the
        # breakout: including the breakout bar would let its own pop in the
        # stock/benchmark ratio inflate both the 52-week proximity and the slope,
        # so the gate could be satisfied by the breakout instead of confirming
        # pre-breakout leadership (the "RS line leading price" concept).
        #
        # Strategy C, being pre-breakout, evaluates the same check on iloc[-1]
        # because there its current bar is part of the base, not a breakout.
        #
        # Slope is the least-squares coefficient over the rs_slope_bars window
        # ending at D-1 (was a two-point today-vs-N-ago diff, fragile to a single
        # noisy endpoint); it must be >= 0.
        # ---------------------------------------------------------------
        rs_series = indicators.get("rs_line")
        if rs_series is None or len(rs_series) < self._rs_slope_bars + 2:
            return False, "strategy_d:rs_line_missing"

        rs_prior = rs_series.iloc[:-1]   # drop the breakout bar; evaluate as of D-1

        rs_ref = float(rs_prior.iloc[-1])
        if pd.isna(rs_ref):
            return False, "strategy_d:rs_line_nan"

        bars_for_52wk = min(252, len(rs_prior))
        rs_52wk_high  = float(rs_prior.iloc[-bars_for_52wk:].max())
        threshold     = rs_52wk_high * (1 - self._rs_high_pct / 100)
        if rs_ref < threshold:
            pct_below = round((rs_52wk_high - rs_ref) / rs_52wk_high * 100, 1)
            return False, f"strategy_d:rs_line_weak_{pct_below}pct_below_peak"

        rs_slope = ind.linreg_slope(rs_prior.iloc[-self._rs_slope_bars:].to_numpy())
        if pd.isna(rs_slope) or rs_slope < 0:
            return False, "strategy_d:rs_slope_negative"

        return True, ""

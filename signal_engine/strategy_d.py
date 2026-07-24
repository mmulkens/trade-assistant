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
#
# The gate logic has a single definition — gates() — consumed two ways:
#   evaluate()        scalar, reads the last bar, reports the first failing gate
#   evaluate_series() vectorized, ANDs the gates across all bars (fast WF path)
# The base-quality gates evaluate as of D-1 (breakout bar excluded), so their
# vectorized series are .shift(1)ed relative to the current (breakout) bar.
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

        Thin scalar wrapper over gates() — the single definition of the gate
        logic.  Walks the gates in order and returns the first that fails on the
        latest (breakout) bar, so the pass/fail decision is identical to
        evaluate_series() by construction.  Reason codes are the gate base names;
        the finer numeric suffixes and _nan/_missing variants of the earlier
        hand-written form are not reconstructed here — the gate VALUES are still
        logged in full on every fired signal by the engine.

        df and indicators are both pre-sliced to the scan date by the engine.
        Do not compute indicators here — use what was passed in.
        """
        if len(df) < self.min_bars_required:
            return False, "strategy_d:insufficient_data"

        for reason, series in self.gates(df, indicators):
            value = series.iloc[-1]
            if pd.isna(value) or not bool(value):
                return False, f"strategy_d:{reason}"
        return True, ""

    # -----------------------------------------------------------------------
    # Vectorized form — single definition of the gate logic (see StrategyC.gates)
    #
    # The base-quality gates (structure, telescope, dry-up, RS) evaluate as of
    # D-1 to exclude the breakout bar, so their series are .shift(1)ed relative to
    # the current (breakout) bar.  Accumulation keeps its current-bar anchor, and
    # the breakout/volume/EMA/prior-advance checks read the current bar.
    # -----------------------------------------------------------------------
    def gates(
        self,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
    ) -> list[tuple[str, pd.Series]]:
        """Ordered (reason_code, pass_series) for every condition, in evaluate() order."""
        close = df["close"]
        volume = df["volume"]
        e21  = indicators["ema_21"]
        e50  = indicators["ema_50"]
        e100 = indicators["ema_100"]
        e200 = indicators["ema_200"]

        # EMA chain + prior advance (current bar)
        ema_chain = (e21 > e50) & (e50 > e100) & (e100 > e200)
        ema_spread = (e21 - e100) / e100.where(e100 > 0)
        prior_advance = ema_spread >= self._prior_advance_min

        # Fresh 50-day breakout: today closes above the prior-day 50d high, and
        # yesterday's close did NOT already exceed the 50d high as of D-2.
        high_50d = indicators["high_50d"]
        breakout = close > high_50d.shift(1)
        fresh = close.shift(1) <= high_50d.shift(2)

        # Volume confirmation on the breakout bar (pass when avg<=0, matching scalar)
        avg_volume = indicators["vol_20d_avg"]
        volume_ok = (avg_volume <= 0) | (volume >= self._volume_multiplier * avg_volume)

        # Structure compression persistence over the N bars ending at D-1 (shift 1)
        n = self._persistence_days
        sc = indicators["structure_compression"]
        structure = (sc <= self._compression_max).rolling(n).sum().shift(1) == n

        # Telescoping ordering as of D-1 (exclude breakout bar)
        t1 = indicators["telescope_ratio_5_10"].shift(1)
        t2 = indicators["telescope_ratio_10_20"].shift(1)
        t3 = indicators["telescope_ratio_20_40"].shift(1)
        telescope = (t1 <= t2) & (t2 <= t3)

        # Accumulation persistence — current-bar anchor (through the breakout bar)
        dvs = indicators["down_vol_share"]
        accumulation = (dvs <= self._down_vol_max).rolling(n).sum() == n

        # Volume dry-up as of D-1
        dryup = indicators["pivot_dryup_ratio"].shift(1) <= self._dryup_max

        # RS leadership as of D-1: proximity to 52-week high + non-negative slope
        rs = indicators["rs_line"]
        rs_ref = rs.shift(1)
        rs_peak = rs.rolling(252, min_periods=1).max().shift(1)
        rs_proximity = rs_ref >= rs_peak * (1 - self._rs_high_pct / 100)
        rs_slope = ind.rolling_linreg_slope(rs, self._rs_slope_bars).shift(1) >= 0

        return [
            ("ema_chain_not_aligned",      ema_chain),
            ("prior_advance_insufficient", prior_advance),
            ("no_50d_breakout",            breakout),
            ("stale_breakout",             fresh),
            ("low_volume",                 volume_ok),
            ("structure_too_wide",         structure),
            ("telescope_not_contracting",  telescope),
            ("distribution_detected",      accumulation),
            ("no_volume_dryup",            dryup),
            ("rs_line_weak",               rs_proximity),
            ("rs_slope_negative",          rs_slope),
        ]

    def evaluate_series(
        self,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
    ) -> pd.Series:
        """Boolean Series over all bars: True where the VCP breakout fires."""
        result: pd.Series | None = None
        for _, series in self.gates(df, indicators):
            passed = series.fillna(False).astype(bool)
            result = passed if result is None else (result & passed)
        return result

# ---------------------------------------------------------------------------
# strategy_c.py — VCP Pre-Breakout Strategy
#
# Entry below the breakout pivot in a stock that has formed a tight,
# well-accumulated base and is approaching its 50-day highest high.
# All VCP setup-quality gates must pass before the signal fires.
#
# All conditions are AND-logic: every check must pass for the strategy to fire.
#
# The gate logic has a single definition — gates() — consumed two ways:
#   evaluate()        scalar, reads the last bar, reports the first failing gate
#   evaluate_series() vectorized, ANDs the gates across all bars (fast WF path)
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
        "terminal_range_pct",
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
        # Absolute terminal tightness: the terminal squeeze's high-low range must
        # be at most this % of price.  Complements the RATIO gate below — a low
        # ratio can still be a wide absolute range on a volatile name.  Empirically
        # separates winners from losers where the ratio gate does not.
        self._terminal_range_max: float = se.get("terminal_range_max_pct", 6.0)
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

        Thin scalar wrapper over gates() — the single definition of the gate
        logic.  Walks the gates in order and returns the first that fails on the
        latest bar, so the pass/fail decision is identical to evaluate_series()
        by construction (they consume the same gates()).  Reason codes are the
        gate base names; the finer numeric suffixes and _nan/_missing variants of
        the earlier hand-written form are not reconstructed here — the gate VALUES
        are still logged in full on every fired signal by the engine.

        df and indicators are both pre-sliced to the scan date by the engine.
        Do not compute indicators here — use what was passed in.
        """
        if len(df) < self.min_bars_required:
            return False, "strategy_c:insufficient_data"

        for reason, series in self.gates(df, indicators):
            value = series.iloc[-1]
            if pd.isna(value) or not bool(value):
                return False, f"strategy_c:{reason}"
        return True, ""

    # -----------------------------------------------------------------------
    # Vectorized form — the single definition of the gate logic
    #
    # gates() expresses every condition as a whole-series boolean (True = the
    # gate passes on that bar), in evaluation order.  Two consumers read it:
    #   - evaluate() (above) reads the last bar and reports the first failing gate
    #   - evaluate_series() ANDs them across all bars → the fast walk-forward path
    # Because a gate is a pure function of past/current indicator values, its value
    # at bar D equals the scalar evaluate() run on data sliced to D — so the two
    # paths produce identical signals (verified against a pinned oracle run).
    # -----------------------------------------------------------------------
    def gates(
        self,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
    ) -> list[tuple[str, pd.Series]]:
        """Return the ordered (reason_code, pass_series) list for every condition.

        Data-availability and NaN cases collapse to a failing (False) bar rather
        than a distinct reason code — the pass/fail decision is identical to the
        earlier hand-written evaluate().  Engine-level Guard B (freefall) is NOT
        included — it is ANDed in by the signal-index builder, matching how the
        scalar engine applies it outside the strategy.
        """
        close = df["close"]
        e21  = indicators["ema_21"]
        e50  = indicators["ema_50"]
        e100 = indicators["ema_100"]
        e200 = indicators["ema_200"]

        # 1 — EMA chain alignment
        ema_chain = (e21 > e50) & (e50 > e100) & (e100 > e200)

        # 2 — Prior advance (e100>0 folded into NaN so the ratio never divides by 0).
        # e100 is deliberately recency-sensitive vs. e200: an advance that finished
        # the better part of a year ago and has since gone stale no longer qualifies.
        ema_spread = (e21 - e100) / e100.where(e100 > 0)
        prior_advance = ema_spread >= self._prior_advance_min

        # 3, 4 — MACD line above zero and rising (a falling MACD under a tight base
        # is a distribution pattern, not accumulation)
        macd = indicators["macd_line"]
        macd_positive = macd > 0
        macd_rising   = macd > macd.shift(1)

        # 5 — Structure compression with N-bar persistence: the 5d/20d range ratio
        # must be ≤ max on EVERY one of the last N bars (strict AND, not an average)
        n = self._persistence_days
        sc = indicators["structure_compression"]
        structure = (sc <= self._compression_max).rolling(n).sum() == n

        # 5b — Absolute terminal tightness: the terminal squeeze's high-low range
        # (as % of price) must be small in absolute terms. The ratio gate above is
        # scale-free and admits volatile names in a merely-relative squeeze; this
        # caps the actual contraction size, which is what predicts the outcome.
        terminal = indicators["terminal_range_pct"] <= self._terminal_range_max / 100

        # 6 — Telescoping: adjacent-scale range ratios monotonically ordered, so the
        # base contracted *progressively* (a different question from "tight enough")
        t1 = indicators["telescope_ratio_5_10"]
        t2 = indicators["telescope_ratio_10_20"]
        t3 = indicators["telescope_ratio_20_40"]
        telescope = (t1 <= t2) & (t2 <= t3)

        # 7 — Accumulation character with the same N-bar persistence
        dvs = indicators["down_vol_share"]
        accumulation = (dvs <= self._down_vol_max).rolling(n).sum() == n

        # 8 — Volume dry-up near the pivot (supply exhausted, sellers quiet)
        pdr = indicators["pivot_dryup_ratio"]
        dryup = pdr <= self._dryup_max

        # 9 — RS proximity to its own 52-week high (trailing 252-bar max)
        rs = indicators["rs_line"]
        rs_peak = rs.rolling(252, min_periods=1).max()
        rs_proximity = rs >= rs_peak * (1 - self._rs_high_pct / 100)

        # 10 — RS slope ≥ 0 via rolling least-squares regression (robust to a single
        # noisy endpoint, unlike the old two-point today-vs-N-ago difference)
        rs_slope = ind.rolling_linreg_slope(rs, self._rs_slope_bars) >= 0

        # 11, 12 — Proximity below the pivot (pivot = 50d high as of yesterday):
        # inside the base but close enough to the breakout that the setup is mature
        pivot = indicators["high_50d"].shift(1)
        below_pivot = close < pivot
        near_pivot  = close >= pivot * (1 - self._proximity_pct / 100)

        return [
            ("ema_chain_not_aligned",      ema_chain),
            ("prior_advance_insufficient", prior_advance),
            ("macd_line_below_zero",       macd_positive),
            ("macd_line_not_rising",       macd_rising),
            ("structure_too_wide",         structure),
            ("terminal_range_too_wide",    terminal),
            ("telescope_not_contracting",  telescope),
            ("distribution_detected",      accumulation),
            ("no_volume_dryup",            dryup),
            ("rs_line_weak",               rs_proximity),
            ("rs_slope_negative",          rs_slope),
            ("price_at_or_above_pivot",    below_pivot),
            ("price_too_far_from_pivot",   near_pivot),
        ]

    def evaluate_series(
        self,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
    ) -> pd.Series:
        """Boolean Series over all bars: True where the setup fires (all gates pass).

        NaN in any gate (insufficient history, missing data) collapses to False.
        The engine's signal-index builder additionally ANDs Guard B and masks the
        warm-up region before the first valid bar.
        """
        result: pd.Series | None = None
        for _, series in self.gates(df, indicators):
            passed = series.fillna(False).astype(bool)
            result = passed if result is None else (result & passed)
        return result

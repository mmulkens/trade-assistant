# ---------------------------------------------------------------------------
# engine.py — Signal Engine orchestrator
#
# Responsibilities:
#   - Load the benchmark and determine the market regime
#   - For each ticker: compute shared indicators once (prepare), then slice
#     to the scan date and call each active strategy (scan)
#   - Assemble the Signal dataclass from strategy results + stop/target math
#   - Log every fired signal and every skip with a reason code
#
# Two-phase design:
#   prepare(tickers)             — loads full OHLCV history and pre-computes
#                                  all required indicators once; returns a dict
#   scan(prepared, as_of_date)   — slices to as_of_date and applies strategy
#                                  logic; no indicator recomputation
#
# This split allows the Walk-Forward runner to call prepare() once before its
# day loop and scan() cheaply on each iteration, reducing indicator cost from
# O(days × tickers) to O(tickers).
#
# Strategy logic lives in separate modules:
#   strategy_a.py — EMA Pullback
#   strategy_b.py — 50-Day Breakout
# ---------------------------------------------------------------------------

from dataclasses import dataclass
from datetime import datetime, timezone
from logging import Logger
from typing import Any, Optional

import pandas as pd

from data_fetcher import cache as cache_store
from . import indicators as ind
from . import ranking as rk
from .indicator_cache import IndicatorCache, fingerprint as _fingerprint
from .strategy_a import StrategyA
from .strategy_b import StrategyB
from .strategy_c import StrategyC
from .strategy_d import StrategyD


# ---------------------------------------------------------------------------
# Strategy registry
#
# Maps config names to strategy classes. Adding a new strategy requires:
#   1. Create the strategy module with required_indicators and evaluate()
#   2. Import and register it here
#   3. Add the name to active_strategies in config.yaml
# No other files need to change.
# ---------------------------------------------------------------------------

_STRATEGY_MODULES: dict[str, type] = {
    "strategy_a": StrategyA,
    "strategy_b": StrategyB,
    "strategy_c": StrategyC,
    "strategy_d": StrategyD,
}


# ---------------------------------------------------------------------------
# Signal — the output contract
# ---------------------------------------------------------------------------

@dataclass
class Signal:
    """Structured trade signal emitted when a setup passes all conditions.

    Every field must be populated before the Risk Layer will accept the signal.
    See Section 13A of trade_assistant_design.md for the full specification.

    IBKR-dependent fields (instrument_id, earnings_flag) are stubbed for Phase 1:
    instrument_id mirrors the ticker string, earnings_flag is always None until
    reqFundamentalData is wired up.
    """

    # --- Core contract fields (required by Risk Layer / Order Executor) ---
    instrument_id: str          # IBKR conid — stubbed as ticker until IBKR integration
    ticker: str                 # Yahoo Finance ticker, e.g. "ASML.AS"
    direction: str              # Always 'long' — shorting out of scope for v1
    entry_price: float          # Last close; the intended entry level
    stop_price: float           # Technical stop — fixed at signal time, not trailing
    target_price: float         # Minimum 2:1 R:R target (entry + 2 × risk)
    signal_type: str            # 'pullback' | 'breakout' | 'pullback+breakout'
    liquidity_class: str        # 'liquid' | 'thin' — affects order type downstream
    conviction: str             # 'standard' | 'elevated'
    signal_timestamp: datetime  # UTC timestamp of signal generation
    earnings_flag: Optional[bool]   # True = binary event within N days; None = stub

    # --- Stop quality flag and component breakdown ---
    stop_capped: bool           # True when stop_hard_cap_pct was applied
    swing_low_stop: float       # Structural stop: min low of last swing_low_period bars
    atr_stop: float             # ATR floor: entry − stop_atr_multiplier × ATR14
    stop_method: str            # Which component set the final stop: 'swing_low' | 'atr_floor' | 'hard_cap'

    # --- Annotation fields (logged and stored, not part of the Risk Layer contract) ---
    strategy_a_fired: bool      # Did EMA Pullback fire?
    strategy_b_fired: bool      # Did Breakout fire?
    strategy_c_fired: bool      # Did VCP Pre-Breakout fire?
    strategy_d_fired: bool      # Did VCP Breakout fire?
    near_52wk_high: bool        # Price within near_52wk_high_pct% of 52-week high?
    market_regime: str          # 'bull' | 'bear' | 'unknown' at scan time
    rs_value: Optional[float]   # Stock / benchmark ratio at signal time

    # VCP diagnostic fields (SE-38/SE-39) — populated on all signals when the
    # VCP indicators are available; None when strategies C/D are not active.
    # Logged on Strategy B signals too so gate distributions can be calibrated
    # against known-outcome trades without waiting for C/D-specific data.
    structure_compression_ratio: Optional[float] = None
    down_vol_share_val: Optional[float]          = None
    pivot_dryup_val: Optional[float]             = None
    rs_proximity_pct_val: Optional[float]        = None
    rs_slope_val: Optional[float]                = None
    # Prior-advance diagnostics: EMA spread over two baselines.  Only the e100
    # variant gates (Strategies C/D); e200 is logged alongside for empirical
    # comparison before deciding whether the longer window should gate too.
    ema_spread_100: Optional[float]              = None
    ema_spread_200: Optional[float]              = None
    # Telescoping ratios (adjacent-scale range ratios) — logged on every signal
    # for calibration; the ordering constraint gates Strategies C/D.
    telescope_ratio_5_10: Optional[float]        = None
    telescope_ratio_10_20: Optional[float]       = None
    telescope_ratio_20_40: Optional[float]       = None

    run_type: str = 'eod'       # 'eod' | 'intraday' — execution context for the signal
    signal_rank: int = 0        # 1 = highest priority; assigned by scan() after ranking


# ---------------------------------------------------------------------------
# SignalEngine
# ---------------------------------------------------------------------------

class SignalEngine:
    """Orchestrates the daily scan across the full watchlist.

    Supports two calling patterns:

    Live mode (unchanged external behaviour):
        signals = engine.scan(tickers)
        Calls prepare() internally and scans as of today.

    Walk-Forward mode (performance-optimised):
        prepared = engine.prepare(tickers, benchmark_df=benchmark_df)
        # ... then in a day loop:
        signals = engine.scan(prepared, as_of_date=sim_date)
        Indicator computation runs once; each loop iteration is a cheap slice.
    """

    def __init__(self, config: dict, logger: Logger, cache=cache_store) -> None:
        self._logger = logger
        self._cache = cache        # walker in WF mode; real cache in live mode
        se = config["signal_engine"]

        # Guard B: freefall rejection — price must not be >X% below its N-day high
        self._drawdown_guard_pct: float = se.get("trend_drawdown_guard_pct", 30.0)
        self._drawdown_period: int = se.get("trend_drawdown_period", 20)

        # Stop placement parameters
        self._swing_low_period: int = se.get("swing_low_period", 10)
        self._stop_atr_mult: float = se.get("stop_atr_multiplier", 1.5)
        self._stop_hard_cap_pct: float = se.get("stop_hard_cap_pct", 8.0)

        self._min_rr: float = se.get("min_rr_ratio", 2.0)
        self._near_52wk_pct: float = se.get("near_52wk_high_pct", 5.0)

        # Liquidity classification
        self._liq_min_turnover: float = se.get("liquidity_min_turnover", 1_000_000)
        self._liq_avg_days: int = se.get("liquidity_avg_days", 20)

        # Market regime benchmark
        self._benchmark: str = se["benchmark"]
        self._regime_filter: bool = bool(se.get("regime_filter", True))
        self._cache_dir: str = config["data_fetcher"]["cache_dir"]
        # Two-EMA regime classification:
        #   strong_bull : close >= EMA200 AND close >= EMA50
        #   weak_bull   : close >= EMA200, close < EMA50 (intermediate trend broken)
        #   bear        : close < EMA200
        self._regime_ema_primary: int = se.get("regime_ema_primary", 200)
        self._regime_ema_secondary: int = se.get("regime_ema_secondary", 50)

        # Benchmark MACD market-regime gate (computed on the benchmark's daily
        # LOW).  When the signal line has been < 0 for macd_regime_confirm_days
        # consecutive sessions the light is red and new entries are halted, in
        # addition to the EMA regime classification above.  These are the same
        # fast/slow/signal params the Report Generator's MACD panels read.
        self._macd_regime_filter: bool = bool(se.get("macd_regime_filter", False))
        self._macd_regime_fast: int = int(se.get("macd_regime_fast", 3))
        self._macd_regime_slow: int = int(se.get("macd_regime_slow", 21))
        self._macd_regime_signal: int = int(se.get("macd_regime_signal", 3))
        self._macd_regime_confirm_days: int = int(se.get("macd_regime_confirm_days", 1))
        # RS slope lookback — used for VCP diagnostic computation (SE-38/SE-39)
        self._rs_slope_bars: int = se.get("rs_slope_bars", 10)

        # VCP gate window params — passed to REGISTRY lambdas so config controls them
        self._structure_short_bars: int = se.get("structure_short_bars", 5)
        self._structure_long_bars: int = se.get("structure_long_bars", 20)
        self._down_vol_bars: int = se.get("down_vol_bars", 20)
        self._pivot_dryup_bars: int = se.get("pivot_dryup_bars", 5)
        self._pivot_dryup_baseline_bars: int = se.get("pivot_dryup_baseline_bars", 50)
        # Telescoping gate windows — the second (longer-horizon) range pair.  The
        # 5/20 pair reuses structure_short/long_bars; only these two are new.
        self._telescope_short_bars: int = se.get("telescope_short_bars", 10)
        self._telescope_long_bars: int = se.get("telescope_long_bars", 40)

        # --- Strategy registry ---
        # Active strategies are declared in config; unknown names are warned and skipped.
        # Each entry is (registry_name, strategy_instance) so _scan_one() can map
        # results back to the Signal annotation fields (strategy_a_fired, strategy_b_fired).
        active_names: list[str] = se.get("active_strategies", ["strategy_a", "strategy_b"])
        self._strategies: list[tuple[str, Any]] = []
        for name in active_names:
            if name in _STRATEGY_MODULES:
                self._strategies.append((name, _STRATEGY_MODULES[name](config)))
            else:
                self._logger.warning({
                    "event": "unknown_strategy",
                    "name": name,
                    "available": sorted(_STRATEGY_MODULES.keys()),
                })

        # MACD periods — threaded into the registry via prepare() so config is
        # the single source of truth (the registry lambdas no longer hardcode them).
        self._macd_fast: int = se.get("macd_fast", 12)
        self._macd_slow: int = se.get("macd_slow", 26)
        self._macd_signal: int = se.get("macd_signal_period", 9)

        # Breakout pivot window — threaded into the high_50d indicator so changing
        # breakout_period moves the pivot window in lock-step with the strategies.
        self._breakout_period: int = se.get("breakout_period", 50)

        # Optional persistent indicator cache (WF tuning speed-up).  When
        # indicator_cache_dir is set, prepare() reads/writes computed indicator
        # series to per-ticker Parquet keyed by price + code fingerprints, so a
        # tuning sweep on static data skips the recompute.  Empty → disabled
        # (live mode gains nothing: price refreshes daily and invalidates it).
        ic_dir: str = se.get("indicator_cache_dir", "")
        self._ind_cache: Optional[IndicatorCache] = IndicatorCache(ic_dir) if ic_dir else None

        # Minimum bars required before any indicator or strategy produces a reliable result
        strat_min = max((s.min_bars_required for _, s in self._strategies), default=0)
        self._min_bars: int = max(
            self._macd_slow + self._macd_signal + 10,   # MACD warm-up
            200 + 10,                                    # EMA200 warm-up — longest EMA in the
                                                         # Guard A chain (21>50>100>200); a
                                                         # barely-converged EMA200 would let
                                                         # short-history tickers pass on an
                                                         # unreliable trend stack.
            self._swing_low_period,
            strat_min,
        )

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    def prepare(
        self,
        tickers: list[str],
        benchmark_df: pd.DataFrame,
    ) -> dict[str, dict]:
        """Pre-compute all required indicators for every ticker over full history.

        benchmark_df is required. It is used for the market regime filter and
        for computing the RS line (stock / benchmark ratio), which Strategy B
        requires as a mandatory filter condition.

        Always reads from the real Parquet cache (cache_store), never from
        self._cache (the walker). The walker is a scanning-time concern: its
        date bound enforces lookahead safety during scan(). prepare() answers
        "give me everything you have on this ticker" — the full dataset.
        Lookahead safety is enforced by the as_of_date slice in _scan_prepared().

        Returns a dict keyed by ticker. Each value is:
            'df':       full OHLCV DataFrame with indicator columns appended
            'ind_cols': list of indicator column names added to df

        Indicators are stored as extra columns on the df so that _scan_prepared()
        can slice the entire dataset (OHLCV + indicators) with a single index
        comparison instead of one per indicator series.

        Call once before a WF day loop and pass the result to scan().
        In live mode, scan(tickers) calls prepare() internally.
        """
        # Union of indicators required by all active strategies, always
        # including rs_line — benchmark_df is mandatory for this reason.
        required: set[str] = set()
        for _, strategy in self._strategies:
            required.update(strategy.required_indicators)
        required.add("rs_line")

        # Resolve each required indicator to (name, kwargs) once; warn on unknowns.
        req: list[tuple[str, dict]] = []
        for name in sorted(required):
            if name not in ind.REGISTRY:
                self._logger.warning({"event": "indicator_not_found", "indicator": name})
                continue
            req.append((name, self._indicator_kwargs(name, benchmark_df)))

        # Load all eligible tickers' OHLCV (full history, no date bound), preserving
        # input order so downstream ranking tie-breaks stay deterministic.  df is
        # OHLCV-only here — the cache's price fingerprint depends on that.
        ohlcv: dict[str, pd.DataFrame] = {}
        for ticker in tickers:
            df = cache_store.load(ticker, self._cache_dir)
            if df is None or len(df) < self._min_bars:
                continue
            ohlcv[ticker] = df.copy()

        if self._ind_cache is not None:
            bench_fp = _fingerprint(benchmark_df, ["close"])
            prepared = self._ind_cache.prepare_all(ohlcv, req, bench_fp)
            self._logger.info({"event": "indicator_cache", **self._ind_cache.stats})
        else:
            prepared = {}
            for ticker, df in ohlcv.items():
                ind_cols: list[str] = []
                for name, kwargs in req:
                    df[name] = ind.compute(name, df, **kwargs)
                    ind_cols.append(name)
                prepared[ticker] = {"df": df, "ind_cols": ind_cols}

        return prepared

    def _indicator_kwargs(self, name: str, benchmark_df: pd.DataFrame) -> dict:
        """Config-threaded parameters for a registry indicator (single source).

        Keeps the param wiring in one place so both the direct and cached prepare
        paths — and the cache's column key — agree exactly on each indicator's
        parameters.
        """
        if name == "rs_line":
            return {"benchmark_df": benchmark_df}
        if name == "high_50d":
            return {"period": self._breakout_period}
        if name in ("macd_line", "macd_signal", "macd_hist"):
            return {"fast": self._macd_fast, "slow": self._macd_slow,
                    "signal_period": self._macd_signal}
        if name == "structure_compression":
            return {"short_bars": self._structure_short_bars, "long_bars": self._structure_long_bars}
        if name == "terminal_range_pct":
            return {"bars": self._structure_short_bars}
        if name == "down_vol_share":
            return {"down_vol_bars": self._down_vol_bars}
        if name == "pivot_dryup_ratio":
            return {"dryup_bars": self._pivot_dryup_bars, "baseline_bars": self._pivot_dryup_baseline_bars}
        if name == "telescope_ratio_5_10":
            return {"short_bars": self._structure_short_bars, "mid_bars": self._telescope_short_bars}
        if name == "telescope_ratio_10_20":
            return {"mid_bars": self._telescope_short_bars, "long_bars": self._structure_long_bars}
        if name == "telescope_ratio_20_40":
            return {"long_bars": self._structure_long_bars, "xlong_bars": self._telescope_long_bars}
        return {}

    def indicator_param_signature(self) -> tuple:
        """Hashable signature of every required indicator's *parameters* (windows,
        MACD periods …) — excluding gate thresholds and the benchmark object.

        Two engines with the same signature produce identical prepared indicators,
        so build_shared()'s prepared_data can be safely reused between them.  The
        walk-forward sweep uses this to refuse reusing shared setup when a variant
        changed an indicator window (which would need a fresh prepare)."""
        required: set[str] = {"rs_line"}
        for _, strategy in self._strategies:
            required.update(strategy.required_indicators)
        sig = []
        for name in sorted(required):
            if name not in ind.REGISTRY:
                continue
            kw = self._indicator_kwargs(name, None)
            scalar = tuple(sorted((k, v) for k, v in kw.items() if k != "benchmark_df"))
            sig.append((name, scalar))
        return tuple(sig)

    def scan(
        self,
        tickers_or_prepared,
        as_of_date=None,
    ) -> list[Signal]:
        """Scan tickers and return all qualifying signals.

        Live mode:   engine.scan(tickers: list[str])
                     Calls prepare() internally and scans as of today.

        WF mode:     engine.scan(prepared: dict, as_of_date=sim_date)
                     Slices pre-computed data to as_of_date; no recomputation.
                     as_of_date should be the last completed trading day (D-1),
                     not the execution day (D), to preserve lookahead safety.
        """
        if isinstance(tickers_or_prepared, list):
            # Live path: prepare + scan in one call (backward-compatible).
            # Benchmark is required: it drives both the regime filter and the
            # RS line computation that Strategy B mandates.
            benchmark_df = self._cache.load(self._benchmark, self._cache_dir)
            if benchmark_df is None or len(benchmark_df) < 200:
                raise RuntimeError(
                    f"Benchmark '{self._benchmark}' could not be loaded or has fewer "
                    f"than 200 bars. Fetch it first with the data fetcher."
                )

            regime = self._market_regime(benchmark_df)
            if self._benchmark_macd_red(benchmark_df):
                self._logger.info({
                    "event": "scan_complete",
                    "tickers_scanned": 0,
                    "signals_fired": 0,
                    "regime": regime,
                    "note": "benchmark_macd_red",
                })
                return []
            prepared = self.prepare(tickers_or_prepared, benchmark_df=benchmark_df)
            return self._scan_prepared(prepared, as_of_date=None, regime=regime, verbose=True)

        else:
            # WF path: prepared data supplied by the runner
            prepared = tickers_or_prepared

            # Regime check on benchmark slice up to as_of_date.
            # self._cache is the walker here — its current_date is D-1, so the
            # load already returns data bounded to the correct simulation date.
            benchmark_df = self._cache.load(self._benchmark, self._cache_dir)
            if benchmark_df is not None and as_of_date is not None:
                cutoff = pd.Timestamp(as_of_date)
                benchmark_slice = benchmark_df[benchmark_df.index <= cutoff]
            else:
                benchmark_slice = benchmark_df

            if benchmark_slice is None or len(benchmark_slice) == 0:
                regime = "unknown"
            else:
                regime = self._market_regime(benchmark_slice)

            # MACD regime gate: halt all entries on a confirmed red benchmark
            # signal (same effect as no strategy accepting the regime — return
            # an empty signal list so the runner enters nothing this day).
            if self._benchmark_macd_red(benchmark_slice):
                self._logger.info({
                    "event": "scan_complete",
                    "tickers_scanned": 0,
                    "signals_fired": 0,
                    "regime": regime,
                    "note": "benchmark_macd_red",
                })
                return []

            # verbose=False: suppress per-ticker skip debug logs during the WF day
            # loop. With 500+ tickers/day over 1000+ days this would write hundreds
            # of thousands of JSON lines and dominate wall-clock time.
            return self._scan_prepared(prepared, as_of_date=as_of_date, regime=regime, verbose=False)

    # -----------------------------------------------------------------------
    # Vectorized fast path (walk-forward) — strategy-agnostic
    # -----------------------------------------------------------------------

    def supports_fast_signals(self) -> bool:
        """True when every active strategy exposes evaluate_series().

        The fast path requires all active strategies to be vectorized; while
        strategies are ported one at a time, the runner falls back to the scalar
        per-day scan() whenever this returns False.
        """
        return bool(self._strategies) and all(
            hasattr(s, "evaluate_series") for _, s in self._strategies
        )

    def build_signal_index(
        self,
        prepared: dict[str, dict],
        as_of_dates: list,
    ) -> dict[str, list[tuple[str, dict[str, bool]]]]:
        """Precompute the fired/not-fired decision for every ticker, once.

        For each ticker, each active strategy's evaluate_series() runs a single
        vectorized pass over full history; the engine-level Guard B (freefall)
        filter and the warm-up mask (first `_min_bars-1` bars) are ANDed in, and
        the result is aligned onto the exact scan calendar the runner will use
        (`as_of_dates`) with forward-fill.  The ffill reproduces the scalar scan's
        "evaluate on the last bar at or before the cutoff" behaviour, including
        scan dates on which a ticker did not trade.

        Returns an inverted index {as_of_date_str: [(ticker, {strategy: fired})]}
        holding only the (date, ticker) pairs where at least one strategy fired.
        Candidates are appended in prepared-dict iteration order — the same order
        the scalar scan builds its signal list — so ranking tie-breaks are identical.
        """
        target = pd.DatetimeIndex(pd.to_datetime(list(as_of_dates)))
        if target.tz is not None:
            target = target.tz_localize(None)
        target = pd.DatetimeIndex(target.normalize()).unique().sort_values()

        mask_n = max(0, self._min_bars - 1)
        index: dict[str, list[tuple[str, dict[str, bool]]]] = {}

        for ticker, data in prepared.items():
            df = data["df"]
            ind = {c: df[c] for c in data["ind_cols"]}

            # Guard B (freefall) — engine-level filter, applied outside strategies.
            recent_high = df["high"].rolling(self._drawdown_period).max()
            guard_b = ((recent_high - df["close"]) / recent_high) <= self._drawdown_guard_pct / 100

            per_strat: dict[str, pd.Series] = {}
            for name, strategy in self._strategies:
                es = getattr(strategy, "evaluate_series", None)
                if es is None:
                    continue
                cand = (es(df, ind) & guard_b).fillna(False).astype(bool)
                if mask_n:
                    cand.iloc[:mask_n] = False    # insufficient history → never fires
                per_strat[name] = cand
            if not per_strat:
                continue

            cand_df = pd.DataFrame(per_strat)
            idx = cand_df.index
            if getattr(idx, "tz", None) is not None:
                idx = idx.tz_localize(None)
            cand_df.index = pd.DatetimeIndex(idx).normalize()

            aligned = cand_df.reindex(target, method="ffill").fillna(False).astype(bool)
            any_fired = aligned.any(axis=1).to_numpy()
            for ts in aligned.index[any_fired]:
                flags = {n: bool(aligned.at[ts, n]) for n in per_strat}
                index.setdefault(ts.strftime("%Y-%m-%d"), []).append((ticker, flags))

        return index

    def scan_indexed(
        self,
        signal_index: dict,
        prepared: dict[str, dict],
        as_of_date,
    ) -> list[Signal]:
        """Fast-path replacement for scan() in walk-forward mode.

        The benchmark regime / MACD-red front-matter and the ranking are identical
        to scan(); only the per-ticker evaluate() loop is replaced by an index
        lookup + _assemble_signal on the (few) firing tickers.
        """
        cutoff = pd.Timestamp(as_of_date)
        benchmark_df = self._cache.load(self._benchmark, self._cache_dir)
        benchmark_slice = (
            benchmark_df[benchmark_df.index <= cutoff] if benchmark_df is not None else None
        )

        if benchmark_slice is None or len(benchmark_slice) == 0:
            regime = "unknown"
        else:
            regime = self._market_regime(benchmark_slice)

        if self._benchmark_macd_red(benchmark_slice):
            self._logger.info({
                "event": "scan_complete", "tickers_scanned": 0, "signals_fired": 0,
                "regime": regime, "note": "benchmark_macd_red",
            })
            return []

        if not any(regime in getattr(s, "accepted_regimes", {regime}) for _, s in self._strategies):
            self._logger.info({
                "event": "scan_complete", "tickers_scanned": 0, "signals_fired": 0,
                "regime": regime, "note": "no_strategy_accepts_regime",
            })
            return []

        strat_by_name = {n: s for n, s in self._strategies}
        candidates = signal_index.get(cutoff.strftime("%Y-%m-%d"), [])

        signals: list[Signal] = []
        for ticker, flags in candidates:
            # Per-strategy regime acceptance — matches _scan_one's handling.
            eff = {
                n: fired and (regime in getattr(strat_by_name[n], "accepted_regimes", {regime}))
                for n, fired in flags.items()
            }
            if not any(eff.values()):
                continue
            data = prepared.get(ticker)
            if data is None:
                continue
            dfx = data["df"]
            dfx = dfx[dfx.index <= cutoff]
            if len(dfx) < self._min_bars:
                continue
            ind_dict = {c: dfx[c] for c in data["ind_cols"]}
            signals.append(self._assemble_signal(ticker, dfx, ind_dict, regime, eff))

        ranked = rk.rank_signals(signals)
        for i, sig in enumerate(ranked):
            sig.signal_rank = i + 1

        self._logger.info({
            "event": "scan_complete",
            "tickers_scanned": len(prepared),
            "signals_fired": len(ranked),
            "regime": regime,
        })
        return ranked

    # -----------------------------------------------------------------------
    # Private helpers
    # -----------------------------------------------------------------------

    def _market_regime(self, df: pd.DataFrame) -> str:
        """Classify the current market regime from the benchmark EMA stack.

        Bullish regime when the faster EMA is above the slower EMA — a
        moving-average stack / golden-cross trend filter:

            'strong_bull'  EMA(secondary, 50) > EMA(primary, 200)
                           The intermediate trend leads the long-term trend.
                           All current strategies (A, B, C, D) require this.
            'bear'         EMA(secondary, 50) <= EMA(primary, 200)
                           No current strategy is active.

        This replaced the earlier price-vs-both-EMAs test: the MA stack is a
        slower, structural filter that does not flip on a single sharp close
        above/below an EMA.  'weak_bull' is no longer produced (kept in the
        strategy accepted_regimes contract for forward compatibility).

        Regime is computed on the benchmark (^GSPC) and is the same for all
        strategies on a given scan day.  Each strategy declares which regimes it
        accepts via its accepted_regimes class attribute.
        """
        ema_primary   = ind.ema(df["close"], self._regime_ema_primary).iloc[-1]    # 200
        ema_secondary = ind.ema(df["close"], self._regime_ema_secondary).iloc[-1]  # 50

        if not self._regime_filter:
            return "strong_bull"   # regime filter disabled → treat as always active

        return "strong_bull" if ema_secondary > ema_primary else "bear"

    def _benchmark_macd_red(self, df: Optional[pd.DataFrame]) -> bool:
        """Return True when the benchmark MACD regime gate is RED (halt entries).

        Computes the fast MACD signal line on the benchmark's daily LOW and
        returns True when it has been below zero for macd_regime_confirm_days
        consecutive sessions.  This gate is independent of the EMA regime
        classification and is ANDed with it: both must be bullish for entries
        to proceed.  Returns False when the filter is disabled or there is not
        enough benchmark history to compute the signal — i.e. it never blocks
        on missing data, it only blocks on a confirmed red reading.
        """
        if not self._macd_regime_filter:
            return False
        if df is None or len(df) < self._macd_regime_slow + self._macd_regime_signal:
            return False
        signal_line = ind.macd_low_signal(
            df, self._macd_regime_fast, self._macd_regime_slow, self._macd_regime_signal
        )
        return ind.sustained_negative(signal_line, self._macd_regime_confirm_days)

    def _scan_prepared(
        self,
        prepared: dict[str, dict],
        as_of_date,
        regime: str,
        verbose: bool = True,
    ) -> list[Signal]:
        """Evaluate all tickers in the prepared dict.

        Slices each ticker's merged df (OHLCV + indicator columns) once per
        ticker to as_of_date, then extracts the indicators dict from columns.
        This costs one O(n) index comparison per ticker rather than one per
        indicator series — a ~10× reduction in slice operations for the WF loop.
        """
        cutoff = pd.Timestamp(as_of_date) if as_of_date is not None else None

        # Fast path: if no active strategy accepts the current regime, skip the
        # entire ticker loop.  This avoids 500+ EMA-chain checks on bear days.
        any_active = any(
            regime in getattr(s, "accepted_regimes", {regime})
            for _, s in self._strategies
        )
        if not any_active:
            self._logger.info({
                "event": "scan_complete",
                "tickers_scanned": 0,
                "signals_fired": 0,
                "regime": regime,
                "note": "no_strategy_accepts_regime",
            })
            return []

        signals: list[Signal] = []
        for ticker, data in prepared.items():
            df = data["df"]
            ind_cols = data["ind_cols"]

            # Single slice covers OHLCV and all indicator columns simultaneously
            if cutoff is not None:
                df = df[df.index <= cutoff]

            if len(df) < self._min_bars:
                continue

            ind_dict = {col: df[col] for col in ind_cols}
            result = self._scan_one(ticker, df, ind_dict, regime, verbose=verbose)
            if result is not None:
                signals.append(result)

        ranked = rk.rank_signals(signals)
        for i, sig in enumerate(ranked):
            sig.signal_rank = i + 1

        self._logger.info({
            "event": "scan_complete",
            "tickers_scanned": len(prepared),
            "signals_fired": len(ranked),
            "regime": regime,
        })
        return ranked

    def _scan_one(
        self,
        ticker: str,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
        regime: str,
        verbose: bool = True,
    ) -> Optional[Signal]:
        """Evaluate a single ticker against pre-computed, pre-sliced data.

        verbose=False suppresses per-ticker skip debug logs. Set by the WF path
        to avoid serialising hundreds of thousands of skip events to disk.
        """

        close = float(df["close"].iloc[-1])

        # Guard B: reject freefalls before lagging EMAs have adjusted.
        # A stock down >30% in 20 days can still show a bullish EMA stack
        # because the slower MAs have not yet caught up to the price collapse.
        recent_high = float(df["high"].iloc[-self._drawdown_period:].max())
        drawdown = (recent_high - close) / recent_high
        if drawdown > self._drawdown_guard_pct / 100:
            if verbose:
                self._logger.debug({
                    "event": "signal_skipped",
                    "ticker": ticker,
                    "reason": f"trend_filter:drawdown_too_large_{round(drawdown * 100, 1)}pct",
                })
            return None

        # --- Delegate to all active strategies ---
        # Each strategy declares which regimes it accepts.  Strategies whose
        # accepted_regimes does not include the current regime are marked
        # inactive for this bar without calling evaluate().
        # Fast path: if no active strategy accepts the current regime, every
        # ticker on this scan day would be skipped — return early.
        strategy_results: dict[str, tuple[bool, str]] = {}
        for name, strategy in self._strategies:
            accepted = getattr(strategy, "accepted_regimes", None)
            if accepted is not None and regime not in accepted:
                strategy_results[name] = (False, f"regime_mismatch:{regime}")
                continue
            fired, reason = strategy.evaluate(df, indicators)
            strategy_results[name] = (fired, reason)

        a_fired, a_reason = strategy_results.get("strategy_a", (False, "inactive"))
        b_fired, b_reason = strategy_results.get("strategy_b", (False, "inactive"))
        c_fired, c_reason = strategy_results.get("strategy_c", (False, "inactive"))
        d_fired, d_reason = strategy_results.get("strategy_d", (False, "inactive"))

        if not any(fired for fired, _ in strategy_results.values()):
            if verbose:
                self._logger.debug({
                    "event": "signal_skipped",
                    "ticker": ticker,
                    "strategy_a_reason": a_reason,
                    "strategy_b_reason": b_reason,
                    "strategy_c_reason": c_reason,
                    "strategy_d_reason": d_reason,
                })
            return None

        return self._assemble_signal(
            ticker, df, indicators, regime,
            {"strategy_a": a_fired, "strategy_b": b_fired,
             "strategy_c": c_fired, "strategy_d": d_fired},
        )

    def _assemble_signal(
        self,
        ticker: str,
        df: pd.DataFrame,
        indicators: dict[str, pd.Series],
        regime: str,
        fired_flags: dict[str, bool],
    ) -> Signal:
        """Build the Signal from a firing ticker's pre-sliced data.

        Shared by both scan paths: the scalar per-day scan (_scan_one) and the
        vectorized fast path (scan_indexed).  Both determine *which* strategies
        fired their own way — scalar via evaluate(), fast via the precomputed
        signal index — then hand the fired flags here for the identical stop /
        target / conviction / diagnostics / logging work.  Keeping this in one
        place is what makes the two paths produce byte-identical signals.
        """
        close   = float(df["close"].iloc[-1])
        a_fired = fired_flags.get("strategy_a", False)
        b_fired = fired_flags.get("strategy_b", False)
        c_fired = fired_flags.get("strategy_c", False)
        d_fired = fired_flags.get("strategy_d", False)

        # Signal type: use the most specific strategy that fired.
        # D is a superset of B (same trigger, stricter gates), so when D fires
        # B also fires — label the signal by the most specific match.
        # C and D are mutually exclusive on any given bar (price below / above pivot).
        if d_fired and a_fired:
            signal_type = "pullback+vcp_breakout"
        elif d_fired:
            signal_type = "vcp_breakout"
        elif c_fired and a_fired:
            signal_type = "pullback+vcp_prebreakout"
        elif c_fired:
            signal_type = "vcp_prebreakout"
        elif b_fired and a_fired:
            signal_type = "pullback+breakout"
        elif b_fired:
            signal_type = "breakout"
        else:
            signal_type = "pullback"

        # --- Stop price (3-step) ---
        # Step 1: structural stop — lowest low of the past swing_low_period bars.
        #         Placing the stop below the most recent swing low means the
        #         trade is invalidated only if price undercuts a level that was
        #         previously defended.
        entry     = close
        swing_low = float(df["low"].iloc[-self._swing_low_period:].min())

        # Step 2: ATR floor — entry minus stop_atr_multiplier × ATR14.
        #         If the swing low is closer to entry than 1.5×ATR, the stop
        #         is too tight and will be triggered by normal intraday noise.
        #         Taking the lower (wider) of the two gives the trade breathing room.
        atr_val      = float(indicators["atr_14"].iloc[-1])
        atr_stop_val = entry - self._stop_atr_mult * atr_val
        stop = min(swing_low, atr_stop_val)
        stop_method  = "swing_low" if swing_low <= atr_stop_val else "atr_floor"

        # Step 3: hard cap — never risk more than stop_hard_cap_pct of entry.
        #         Prevents extreme stops on volatile or thinly traded names.
        max_risk    = entry * (self._stop_hard_cap_pct / 100)
        stop_capped = (entry - stop) > max_risk
        if stop_capped:
            stop        = entry - max_risk
            stop_method = "hard_cap"
        stop = round(stop, 4)

        risk   = entry - stop
        target = round(entry + self._min_rr * risk, 4)

        # --- Conviction annotation ---
        # Elevated only when A+B fire together — a pullback into the EMA21
        # that coincides with a 50-day breakout, two independent confirmations.
        # Each strategy manages its own EMA and quality gates; conviction is the
        # one cross-strategy signal that requires the engine's combined view.
        # near_52wk_high is kept as a diagnostic field on Signal but no longer
        # drives conviction (it was inverse-predictive for breakout strategies).
        bars_for_52wk = min(252, len(df))
        near_52wk = close >= float(df["high"].iloc[-bars_for_52wk:].max()) * (
            1 - self._near_52wk_pct / 100
        )
        conviction = "elevated" if (a_fired and b_fired) else "standard"

        # --- Liquidity classification ---
        liquidity_class = self._classify_liquidity(df)

        # --- RS line (annotation + Strategy B/C/D filter) ---
        # The rs_value on the Signal is always the raw ratio at signal time.
        # Strategy B/C/D evaluate() enforce the RS filter before we get here.
        rs_series = indicators.get("rs_line")
        rs_val = self._last_valid(rs_series, 6)

        # --- VCP diagnostic fields (SE-38 / SE-39) ---
        # Computed on every signal whenever the VCP indicators were pre-computed.
        # This includes Strategy B-only signals so that gate value distributions
        # can be calibrated against known trade outcomes (SE-39).
        sc_ratio = self._last_valid(indicators.get("structure_compression"), 4)
        dvs_val  = self._last_valid(indicators.get("down_vol_share"), 4)
        pdr_val  = self._last_valid(indicators.get("pivot_dryup_ratio"), 4)

        # Telescoping ratios — logged on every signal (gate applies only in C/D).
        tele_5_10  = self._last_valid(indicators.get("telescope_ratio_5_10"), 4)
        tele_10_20 = self._last_valid(indicators.get("telescope_ratio_10_20"), 4)
        tele_20_40 = self._last_valid(indicators.get("telescope_ratio_20_40"), 4)

        # Prior-advance diagnostics: EMA spread relative to the 100- and 200-EMA
        # baselines.  Logged on every signal; only the e100 variant gates in C/D.
        e21_v  = self._last_valid(indicators.get("ema_21"), 6)
        e100_v = self._last_valid(indicators.get("ema_100"), 6)
        e200_v = self._last_valid(indicators.get("ema_200"), 6)
        ema_spread_100 = (
            round((e21_v - e100_v) / e100_v, 6)
            if e21_v is not None and e100_v is not None and e100_v > 0 else None
        )
        ema_spread_200 = (
            round((e21_v - e200_v) / e200_v, 6)
            if e21_v is not None and e200_v is not None and e200_v > 0 else None
        )

        rs_prox: Optional[float] = None
        rs_slope: Optional[float] = None
        if rs_series is not None and len(rs_series) >= self._rs_slope_bars + 1:
            rs_now = float(rs_series.iloc[-1])
            if not pd.isna(rs_now):
                bars_52wk = min(252, len(rs_series))
                rs_peak   = float(rs_series.iloc[-bars_52wk:].max())
                if rs_peak > 0:
                    rs_prox = round((rs_peak - rs_now) / rs_peak * 100, 2)
                # Slope via linear regression over the rs_slope_bars window,
                # matching the gate logic in Strategies C/D (was a two-point diff).
                slope = ind.linreg_slope(rs_series.iloc[-self._rs_slope_bars:].to_numpy())
                if not pd.isna(slope):
                    rs_slope = round(slope, 8)

        signal = Signal(
            instrument_id=ticker,
            ticker=ticker,
            direction="long",
            entry_price=round(entry, 4),
            stop_price=stop,
            target_price=target,
            signal_type=signal_type,
            liquidity_class=liquidity_class,
            conviction=conviction,
            signal_timestamp=datetime.now(timezone.utc),
            earnings_flag=None,
            stop_capped=stop_capped,
            swing_low_stop=round(swing_low, 4),
            atr_stop=round(atr_stop_val, 4),
            stop_method=stop_method,
            strategy_a_fired=a_fired,
            strategy_b_fired=b_fired,
            strategy_c_fired=c_fired,
            strategy_d_fired=d_fired,
            near_52wk_high=near_52wk,
            market_regime=regime,
            rs_value=rs_val,
            structure_compression_ratio=sc_ratio,
            down_vol_share_val=dvs_val,
            pivot_dryup_val=pdr_val,
            rs_proximity_pct_val=rs_prox,
            rs_slope_val=rs_slope,
            ema_spread_100=ema_spread_100,
            ema_spread_200=ema_spread_200,
            telescope_ratio_5_10=tele_5_10,
            telescope_ratio_10_20=tele_10_20,
            telescope_ratio_20_40=tele_20_40,
            run_type='eod',
        )

        macd_hist_series = indicators.get("macd_hist")
        self._logger.info({
            "event": "signal_fired",
            "ticker": ticker,
            "signal_type": signal_type,
            "conviction": conviction,
            "entry": signal.entry_price,
            "stop": signal.stop_price,
            "stop_method": stop_method,
            "swing_low_stop": signal.swing_low_stop,
            "atr_stop": signal.atr_stop,
            "target": signal.target_price,
            "risk_pct": round((entry - stop) / entry * 100, 2),
            "stop_capped": stop_capped,
            "liquidity_class": liquidity_class,
            "strategy_a": a_fired,
            "strategy_b": b_fired,
            "strategy_c": c_fired,
            "strategy_d": d_fired,
            "near_52wk_high": near_52wk,
            "rs_value": rs_val,
            "macd_hist": round(float(macd_hist_series.iloc[-1]), 6) if macd_hist_series is not None else None,
            "atr": round(atr_val, 4),
            "vcp_structure_compression": sc_ratio,
            "vcp_down_vol_share": dvs_val,
            "vcp_pivot_dryup": pdr_val,
            "vcp_rs_proximity_pct": rs_prox,
            "vcp_rs_slope": rs_slope,
            "vcp_ema_spread_100": ema_spread_100,
            "vcp_ema_spread_200": ema_spread_200,
            "vcp_telescope_5_10": tele_5_10,
            "vcp_telescope_10_20": tele_10_20,
            "vcp_telescope_20_40": tele_20_40,
        })
        return signal

    @staticmethod
    def _last_valid(series: Optional[pd.Series], ndigits: int) -> Optional[float]:
        """Return the rounded last value of a series, or None if absent/empty/NaN.

        Used to extract annotation values (rs_value, VCP diagnostics) uniformly:
        an indicator that was not pre-computed (None), has no rows, or whose
        latest reading is NaN all collapse to None on the Signal.
        """
        if series is None or len(series) == 0:
            return None
        v = float(series.iloc[-1])
        return None if pd.isna(v) else round(v, ndigits)

    def _classify_liquidity(self, df: pd.DataFrame) -> str:
        """Return 'liquid' or 'thin' based on average daily price×volume turnover."""
        last_n = df.iloc[-self._liq_avg_days:]
        avg_turnover = float((last_n["close"] * last_n["volume"]).mean())
        return "thin" if avg_turnover < self._liq_min_turnover else "liquid"

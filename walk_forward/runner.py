# ---------------------------------------------------------------------------
# runner.py — WalkForwardRunner: the walk-forward simulation orchestrator
#
# Responsibilities:
#   - Enforce state isolation (wf_sim.db ≠ risk.db at startup)
#   - Build and configure all pipeline components for the simulation
#   - Drive the day loop: scan on D-1 → advance to D → enter → exit → equity
#   - Route P&L from exits back into portfolio_value for the next day's sizing
#   - Leave open positions as-is at sim end (exit_date=NULL, excluded from P&L)
#   - Persist the full run record to wf_sim.db for summary analysis
#
# Components used:
#   - DataFrameWalker  — time-bounded cache replacing data_fetcher.cache
#   - SignalEngine     — injected with walker (SE-25) for lookahead-safe scans
#   - RiskLayer        — reused unchanged; pointed at wf_sim.db for isolation
#   - SimPositionManager — gap-aware exits, ATR trail, time-exit
#   - risk_layer.state / position_manager.state — direct DB helpers for
#     stop/trail/peak updates (mirrors what the live Position Manager does)
#
# Key design decisions:
#   - Scan runs while walker is still at D-1 so entry_price = D-1's close.
#     Walker advances to D afterwards; entries and exits both use D's bar.
#   - Entries precede exits: orders placed at/near D's open, PM evaluates
#     the full session (including positions opened that same morning).
#   - Gap check on entry: if bar_D.low > limit_price → 'rejected_gap', no fill.
#     Gap-down (bar_D.low ≤ limit_price): fill at limit_price (D-1 close × 1.005).
#   - portfolio_value_stub is kept current by mutating the wf_config dict and
#     the RiskLayer instance (_portfolio_value_stub) after every exit.
#   - RL state tables are cleared at run start so each simulation starts clean.
# ---------------------------------------------------------------------------

from __future__ import annotations

import copy
import sqlite3

from dataclasses import dataclass
from logging import Logger
from pathlib import Path

import pandas as pd

from data_fetcher import cache as real_cache
from risk_layer.layer import RiskLayer
from risk_layer import state as rl_state
from position_manager import state as pm_state
from signal_engine.engine import SignalEngine
from signal_engine import indicators as ind
from utils import pm_math as pm

from . import storage
from . import driver
from .walker import DataFrameWalker
from .sim_pm import SimPositionManager


@dataclass
class SharedSetup:
    """Threshold-independent, expensive resources reusable across a parameter sweep.

    A parameter sweep that only varies gate *thresholds* recomputes the same
    walker (price load), indicators (prepare), and benchmark regime on every run.
    build_shared() computes them once; run(shared=...) reuses them, so only the
    threshold-dependent work (signal index + the portfolio day loop) reruns.
    Valid only across variants with identical *indicator* params (windows) —
    changing a window param requires a fresh build_shared (indicators differ).
    """

    walker: DataFrameWalker
    eligible: list
    sim_dates: list
    bench_full_df: pd.DataFrame
    prepared_data: dict
    regime_red: pd.Series
    signature: tuple = ()   # indicator-param signature the prepared_data was built with


class WalkForwardRunner:
    """Drives the walk-forward simulation end-to-end.

    Usage:
        runner = WalkForwardRunner(config, logger)
        run_id = runner.run(tickers)         # blocks until complete
        # inspect wf_sim.db for results
    """

    def __init__(self, config: dict, logger: Logger) -> None:
        self._config = config
        self._logger = logger

        wf = config["walk_forward"]
        self._wf_db_path: str = wf["wf_db_path"]
        self._min_warmup_bars: int = int(wf.get("min_warmup_bars", 200))
        # Vectorized signal fast path: precompute all signals once instead of
        # re-scanning every ticker each day. Falls back to the scalar per-day scan
        # when off, or when an active strategy is not yet vectorized. See
        # SignalEngine.build_signal_index / scan_indexed.
        self._fast_signals: bool = bool(wf.get("fast_signals", False))
        self._benchmark: str = config["signal_engine"]["benchmark"]
        self._cache_dir: str = config["data_fetcher"]["cache_dir"]
        self._atr_period: int = int(config["position_manager"]["atr_period"])

        # Per-position MACD drawdown protection.  The TRIGGER is the benchmark
        # MACD *regime* (signal_engine.macd_regime_*) turning red — the same
        # signal that gates entries — computed here so the exit loop can react on
        # day D.  The per-position CONDITION (the position's own daily-low MACD)
        # is evaluated in the driver from position_manager.macd_protect_*.
        pm_cfg = config["position_manager"]
        se_cfg = config["signal_engine"]
        self._macd_protect_enabled: bool = bool(pm_cfg.get("macd_protect_enabled", False))
        self._macd_regime_fast: int = int(se_cfg.get("macd_regime_fast", 3))
        self._macd_regime_slow: int = int(se_cfg.get("macd_regime_slow", 21))
        self._macd_regime_signal: int = int(se_cfg.get("macd_regime_signal", 3))
        self._macd_regime_confirm_days: int = int(se_cfg.get("macd_regime_confirm_days", 1))

        # Fail loudly if someone accidentally points wf_db at the live risk DB
        original_risk_db = Path(config["risk"]["db_path"]).resolve()
        wf_db = Path(self._wf_db_path).resolve()
        assert original_risk_db != wf_db, (
            f"walk_forward.wf_db_path must not equal risk.db_path — got {wf_db}"
        )

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    def _compute_sim_dates(self, bench_full: pd.DataFrame) -> list:
        """Benchmark-driven simulation dates (warmup-clipped or sim_start-clipped)."""
        bench_idx = bench_full.index
        if bench_idx.tz is not None:
            bench_idx = bench_idx.tz_localize(None)

        if len(bench_idx) < self._min_warmup_bars:
            raise RuntimeError(
                f"Benchmark has {len(bench_idx)} bars; need {self._min_warmup_bars} for warmup"
            )

        # Simulation starts after the warmup window, or at a manually configured date.
        # sim_start from config clips the benchmark index so warmup still uses all
        # bars before that date — indicator state is fully primed on day one.
        cfg_sim_start: str = self._config["walk_forward"].get("sim_start", "") or ""
        if cfg_sim_start:
            cutoff = pd.Timestamp(cfg_sim_start)
            sim_dates = [d for d in bench_idx if d >= cutoff]
            if not sim_dates:
                raise RuntimeError(f"sim_start '{cfg_sim_start}' is after the last benchmark date")
            bars_before = sum(1 for d in bench_idx if d < cutoff)
            if bars_before < self._min_warmup_bars:
                raise RuntimeError(
                    f"sim_start '{cfg_sim_start}' leaves only {bars_before} warmup bars "
                    f"(need {self._min_warmup_bars})"
                )
        else:
            sim_dates = list(bench_idx[self._min_warmup_bars:])

        if not sim_dates:
            raise RuntimeError("No simulation dates remain after the warmup period")
        return sim_dates

    def build_shared(self, tickers: list[str]) -> SharedSetup:
        """Build the threshold-independent, expensive resources once.

        Walker (price load), eligibility, sim dates, benchmark frame, the prepared
        indicator set, and the benchmark MACD-red series — none of which depend on
        gate thresholds.  Pass the result to run(shared=...) across a sweep to skip
        rebuilding them.  Indicators are prepared with self._config's params, so a
        sweep sharing this must vary only thresholds, not indicator windows.
        """
        logger = self._logger
        all_tickers = list(set(tickers + [self._benchmark]))
        walker = DataFrameWalker(all_tickers, self._cache_dir)

        eligible = self._eligible_tickers(walker, tickers)
        logger.info({"event": "wf_universe", "total_tickers": len(tickers),
                     "eligible_tickers": len(eligible)})

        bench_full = walker.get(self._benchmark)
        if bench_full is None:
            raise RuntimeError(f"Benchmark {self._benchmark!r} not in walker cache")
        sim_dates = self._compute_sim_dates(bench_full)

        # Full-history benchmark from the real cache (RS line + regime warm-up).
        bench_full_df = real_cache.load(self._benchmark, self._cache_dir)
        signal_engine = SignalEngine(self._config, logger, cache=walker)
        logger.info({"event": "wf_preparing_indicators", "tickers": len(eligible)})
        prepared_data = signal_engine.prepare(eligible, benchmark_df=bench_full_df)
        logger.info({"event": "wf_indicators_ready", "tickers_prepared": len(prepared_data)})

        regime_red = self._build_regime_red(bench_full_df)
        return SharedSetup(walker, eligible, sim_dates, bench_full_df, prepared_data,
                           regime_red, signal_engine.indicator_param_signature())

    def run(self, tickers: list[str], shared: "SharedSetup | None" = None) -> str:
        """Execute the full simulation. Returns the run_id string.

        shared: optional pre-built resources from build_shared() to reuse across a
        parameter sweep (skips walker/indicator/regime rebuild).  Built internally
        when omitted, preserving the standard single-run behaviour.
        """
        logger = self._logger

        # Build an isolated config where risk.db_path → wf_sim.db.
        # Keeps all RL writes out of the live risk.db.
        wf_config = copy.deepcopy(self._config)
        wf_config["risk"]["db_path"] = self._wf_db_path

        portfolio_value: float = float(wf_config["risk"]["portfolio_value_stub"])

        # --- Init databases ---
        Path(self._wf_db_path).parent.mkdir(parents=True, exist_ok=True)
        rl_state.init_db(self._wf_db_path)    # risk_positions, system_state
        storage.init_db(self._wf_db_path)      # wf_runs, wf_positions, wf_signals, wf_equity_curve

        # Clear RL tables so each run starts from a clean slate
        with sqlite3.connect(self._wf_db_path) as conn:
            conn.execute("DELETE FROM risk_positions")
            conn.execute("DELETE FROM system_state")
            conn.commit()

        # --- Shared (threshold-independent) resources: reuse or build ---
        if shared is None:
            shared = self.build_shared(tickers)
        walker        = shared.walker
        eligible      = shared.eligible
        sim_dates     = shared.sim_dates
        bench_full_df = shared.bench_full_df
        prepared_data = shared.prepared_data
        regime_red    = shared.regime_red

        sim_start = sim_dates[0].strftime("%Y-%m-%d")
        sim_end   = sim_dates[-1].strftime("%Y-%m-%d")

        # --- Create run record ---
        run_id = storage.create_run(
            db_path=self._wf_db_path,
            sim_start=sim_start,
            sim_end=sim_end,
            portfolio_start=portfolio_value,
        )

        # --- Instantiate pipeline components ---
        signal_engine = SignalEngine(wf_config, logger, cache=walker)
        risk_layer    = RiskLayer(wf_config, logger)
        sim_pm        = SimPositionManager(wf_config)

        # Safety: reused shared prepared_data must have been built with the same
        # indicator params as this variant (only gate thresholds may differ across
        # a sweep).  A window-param change would make the cached indicators wrong.
        if shared.signature and signal_engine.indicator_param_signature() != shared.signature:
            raise RuntimeError(
                "shared prepared_data was built with different indicator params than "
                "this run's config — rebuild build_shared() for window-param changes"
            )

        # In-memory map: ticker → wf_positions row id for currently open positions.
        # Required because storage.record_position_close / update_position_stop
        # need the wf_positions id, which is not stored in risk_positions.
        ticker_to_wf_id: dict[str, int] = {}
        total_trades = 0

        logger.info({
            "event": "wf_run_started",
            "run_id": run_id,
            "sim_start": sim_start,
            "sim_end": sim_end,
            "sim_days": len(sim_dates),
            "universe_size": len(eligible),
            "portfolio_start": portfolio_value,
        })

        # =======================================================================
        # Day loop
        # =======================================================================
        tob_pct: float = float(wf_config["costs"]["tob_pct"])
        entry_buffer_pct: float = float(wf_config["orders"]["entry_buffer_pct"])

        # Seed walker to the last bar before the first sim day so that the
        # first scan() call sees D-1 data (not D's bar, which hasn't opened yet).
        # (walker is shared across a sweep; advance() is stateless so re-seeding
        # back to the start each variant is safe.)
        walker.advance(sim_dates[0] - pd.Timedelta(days=1))
        prev_date_str: str = (sim_dates[0] - pd.Timedelta(days=1)).strftime("%Y-%m-%d")

        # prepared_data / bench_full_df / regime_red come from `shared` (built once
        # per sweep in build_shared) — indicators are threshold-independent, so a
        # threshold sweep reuses them across variants.

        # Build the vectorized signal index once (fast path). as_of_dates is the
        # exact set of scan dates the day loop will request: the seed day (D-1 of
        # the first sim day) plus every sim day except the last (each day scans
        # the previous day's close).
        as_of_dates = [sim_dates[0] - pd.Timedelta(days=1)] + list(sim_dates[:-1])
        use_fast = self._fast_signals and signal_engine.supports_fast_signals()
        signal_index: dict | None = None
        if use_fast:
            logger.info({"event": "wf_building_signal_index", "scan_dates": len(as_of_dates)})
            signal_index = signal_engine.build_signal_index(prepared_data, as_of_dates)
            logger.info({"event": "wf_signal_index_ready", "signal_dates": len(signal_index)})
        elif self._fast_signals:
            logger.info({"event": "wf_fast_signals_unavailable",
                         "reason": "an active strategy lacks evaluate_series; using scalar scan"})

        for date in sim_dates:
            date_str = date.strftime("%Y-%m-%d")

            # Benchmark MACD regime for today (per-position protection trigger).
            regime_red_today = bool(regime_red.get(date.normalize(), False))

            # Reset the daily loss limit flag — mirrors live trading where it expires at midnight.
            rl_state.clear_trading_pause(self._wf_db_path)

            # ---------------------------------------------------------------
            # Step 1 — Scan for signals on D-1 data
            # prepared_data contains full history; passing as_of_date=prev_date_str
            # slices each ticker's df and indicators to D-1, so df.iloc[-1] is
            # D-1's close. entry_price = D-1's close for all signals.
            # scan() returns signals already ranked (signal_rank=1 is best).
            # ---------------------------------------------------------------
            ranked = (
                signal_engine.scan_indexed(signal_index, prepared_data, prev_date_str)
                if use_fast
                else signal_engine.scan(prepared_data, as_of_date=prev_date_str)
            )

            # Advance walker to D — all subsequent bar reads expose today's OHLCV.
            walker.advance(date)

            # ---------------------------------------------------------------
            # Step 2 — Try to enter signals queued from D-1's scan
            # limit_price = entry_price × (1 + entry_buffer_pct / 100)
            #   (D-1's close × 1.005 — the marketable limit order price)
            # Gap-up miss:  bar_D.low > limit_price → 'rejected_gap', no fill.
            # Gap-down/flat: bar_D.low ≤ limit_price → fill at limit_price.
            # ---------------------------------------------------------------
            open_tickers = {p["ticker"] for p in rl_state.get_open_positions(self._wf_db_path)}

            for signal in ranked:
                if signal.ticker in open_tickers:
                    continue  # already open from a prior day

                decision = risk_layer.evaluate(signal)

                stop_pct = (
                    round((signal.entry_price - signal.stop_price) / signal.entry_price * 100, 4)
                    if signal.entry_price > 0 else None
                )

                # Determine fill outcome: RL gate first, then gap check on D's bar.
                fill_price: float | None = None
                if not decision.approved:
                    action = f"skipped:{decision.reject_reason}"
                else:
                    limit_price = round(signal.entry_price * (1 + entry_buffer_pct / 100), 4)
                    df_today = walker.load(signal.ticker, self._cache_dir)
                    if df_today is None or len(df_today) == 0:
                        action = "skipped:no_bar_on_fill_day"
                    elif float(df_today.iloc[-1]["low"]) > limit_price:
                        action = "rejected_gap"
                    else:
                        action = "entered"
                        fill_price = limit_price

                storage.record_signal(
                    db_path=self._wf_db_path,
                    run_id=run_id,
                    signal_date=prev_date_str,
                    ticker=signal.ticker,
                    signal_type=signal.signal_type,
                    conviction=signal.conviction,
                    entry_price=signal.entry_price,
                    stop_price=signal.stop_price,
                    stop_pct=stop_pct,
                    target_price=signal.target_price,
                    stop_type=signal.stop_method,
                    signal_rank=signal.signal_rank,
                    action=action,
                )

                if fill_price is None:
                    continue

                entry_commission = pm.tob_commission(fill_price, decision.shares, tob_pct)

                risk_layer.open_position(
                    decision=decision,
                    fill_price=fill_price,
                    fill_timestamp=date_str + "T00:00:00+00:00",
                    entry_commission=entry_commission,
                    bot_initiated=True,
                    peak_price=fill_price,
                )

                wf_pos_id = storage.record_position_open(
                    db_path=self._wf_db_path,
                    run_id=run_id,
                    ticker=signal.ticker,
                    entry_date=date_str,
                    entry_price=fill_price,
                    stop_price=signal.stop_price,
                    shares=decision.shares,
                    risk_amount=decision.risk_amount,
                    entry_commission=entry_commission,
                    signal_type=signal.signal_type,
                    conviction=signal.conviction,
                )
                ticker_to_wf_id[signal.ticker] = wf_pos_id
                open_tickers.add(signal.ticker)
                total_trades += 1

                logger.info({
                    "event": "wf_entry",
                    "run_id": run_id,
                    "date": date_str,
                    "ticker": signal.ticker,
                    "fill_price": fill_price,
                    "shares": decision.shares,
                    "risk_amount": decision.risk_amount,
                    "conviction": signal.conviction,
                })

            # ---------------------------------------------------------------
            # Step 3 — Process exits for all open positions (incl. today's entries)
            # ---------------------------------------------------------------
            open_positions = rl_state.get_open_positions(self._wf_db_path)

            for pos in open_positions:
                ticker = pos["ticker"]
                df = walker.load(ticker, self._cache_dir)
                if df is None or len(df) < self._atr_period + 1:
                    continue  # no data for today; hold, re-evaluate tomorrow

                today_bar     = df.iloc[-1]
                current_price = float(today_bar["close"])
                trading_days  = self._count_trading_days(pos, date, sim_dates)

                # Shared per-bar driver: updates pos['peak_price'] in-memory,
                # computes ATR14, and runs the SimPositionManager evaluation.
                # The Report Generator drives this same function to replay the
                # trail line for its charts, so the two paths cannot diverge.
                advance = driver.advance_one_bar(
                    sim=sim_pm,
                    position=pos,
                    df=df,
                    config=wf_config,
                    atr_period=self._atr_period,
                    signal_queue=ranked,
                    all_open_positions=open_positions,
                    trading_days=trading_days,
                    regime_red=regime_red_today,
                )
                result = advance.result

                # Persist a new peak high to the DB (driver advanced it in-memory)
                if advance.peak_updated:
                    pm_state.update_peak_price(ticker, current_price, self._wf_db_path)

                if result.closed:
                    sim_closed_at = date_str + "T00:00:00+00:00"
                    risk_layer.close_position(ticker, result.exit_price, result.exit_reason, sim_closed_at)

                    wf_pos_id = ticker_to_wf_id.get(ticker)
                    if wf_pos_id is not None:
                        storage.record_position_close(
                            db_path=self._wf_db_path,
                            position_db_id=wf_pos_id,
                            exit_date=date_str,
                            exit_price=result.exit_price,
                            exit_commission=result.exit_commission,
                            gross_pnl=result.gross_pnl,
                            net_pnl=result.net_pnl,
                            exit_reason=result.exit_reason,
                            gap_filled=result.gap_filled,
                        )
                        del ticker_to_wf_id[ticker]

                    portfolio_value += result.net_pnl
                    wf_config["risk"]["portfolio_value_stub"] = portfolio_value
                    risk_layer.set_portfolio_value(portfolio_value)

                    logger.info({
                        "event": "wf_exit",
                        "run_id": run_id,
                        "date": date_str,
                        "ticker": ticker,
                        "reason": result.exit_reason,
                        "exit_price": result.exit_price,
                        "net_pnl": result.net_pnl,
                        "portfolio_value": round(portfolio_value, 2),
                    })

                else:
                    # Persist stop advance or trail activation if state changed
                    new_stop = result.new_stop
                    if new_stop > float(pos["stop_price"]):
                        new_rps      = float(pos["entry_price"]) - new_stop
                        new_risk_amt = max(0.0, int(pos["shares"]) * new_rps)
                        pm_state.update_position_stop(
                            ticker, new_stop, new_rps, new_risk_amt, self._wf_db_path
                        )
                        wf_pos_id = ticker_to_wf_id.get(ticker)
                        if wf_pos_id is not None:
                            storage.update_position_stop(self._wf_db_path, wf_pos_id, new_stop)

                    if result.trail_activated:
                        pm_state.activate_trail(ticker, current_price, self._wf_db_path)

            # ---------------------------------------------------------------
            # Step 4 — Daily equity snapshot
            # ---------------------------------------------------------------
            n_open = len(rl_state.get_open_positions(self._wf_db_path))
            storage.record_equity(self._wf_db_path, run_id, date_str, portfolio_value, n_open)

            # Advance D-1 tracker for the next iteration's scan and signal_date.
            prev_date_str = date_str

        # =======================================================================
        # Simulation complete — positions still open are left as-is (exit_date=NULL).
        # They are excluded from P&L statistics by summary.py (WHERE exit_date IS NOT NULL).
        # =======================================================================
        open_at_end = len(rl_state.get_open_positions(self._wf_db_path))

        # Final run record update
        storage.close_run(self._wf_db_path, run_id, portfolio_value, total_trades)

        logger.info({
            "event": "wf_run_complete",
            "run_id": run_id,
            "portfolio_start": float(self._config["risk"]["portfolio_value_stub"]),
            "portfolio_end": round(portfolio_value, 2),
            "total_trades": total_trades,
            "open_at_end": open_at_end,
        })

        return run_id

    # -----------------------------------------------------------------------
    # Private helpers
    # -----------------------------------------------------------------------

    def _build_regime_red(self, bench_df) -> pd.Series:
        """Per-date boolean Series: True when the benchmark MACD regime is RED.

        Red = the benchmark daily-low MACD signal line has been < 0 for
        macd_regime_confirm_days consecutive sessions — the same definition the
        SignalEngine uses to gate entries.  Used here as the *trigger* for the
        per-position protection in the exit loop (the per-position *condition* —
        the stock's own MACD — is evaluated in the driver).

        Indexed by tz-naive normalised date for direct .get(date, False) lookup.
        Empty (all-False) when protection is disabled or history is too short.
        """
        if not self._macd_protect_enabled or bench_df is None:
            return pd.Series(dtype=bool)
        if len(bench_df) < self._macd_regime_slow + self._macd_regime_signal:
            return pd.Series(dtype=bool)

        signal_line = ind.macd_low_signal(
            bench_df,
            self._macd_regime_fast,
            self._macd_regime_slow,
            self._macd_regime_signal,
        )
        # Rolling all-negative test: sum of the boolean (signal < 0) over the
        # confirmation window equals the window length only when every day in it
        # is negative.  Warmup rows yield NaN → comparison False (correct: not
        # enough history to confirm a red regime).
        n = self._macd_regime_confirm_days
        red = (signal_line < 0).rolling(n).sum() == n

        idx = red.index
        if getattr(idx, "tz", None) is not None:
            idx = idx.tz_localize(None)
        red.index = idx.normalize()
        return red

    def _eligible_tickers(self, walker: DataFrameWalker, tickers: list[str]) -> list[str]:
        """Return tickers that have Parquet data loaded in the walker.

        Any ticker present in the walker cache is considered eligible — the data
        fetcher was run with history_days matching min_ticker_days, so if the
        file exists it has sufficient history by construction.
        """
        return [t for t in tickers if walker.get(t) is not None]

    @staticmethod
    def _count_trading_days(
        position: dict,
        current_date: pd.Timestamp,
        sim_dates: list[pd.Timestamp],
    ) -> int:
        """Count trading sessions between the position's entry date and current_date.

        Uses fill_timestamp (the simulated entry date the runner stamps on every
        fill) rather than opened_at, which add_position() sets to the real
        wall-clock time. In a walk-forward run opened_at is always the present
        day while sim_dates are historical, so reading it would make every
        position appear to have entered "today", yield trading_days=0, and
        permanently disable the time-exit gate. fill_timestamp is the correct
        sim date; opened_at is kept only as a fallback for live-mode rows.
        """
        entry_raw = position.get("fill_timestamp") or position["opened_at"]
        entry_ts = pd.Timestamp(entry_raw[:10])
        return sum(1 for d in sim_dates if entry_ts <= d <= current_date)

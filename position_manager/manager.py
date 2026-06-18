# ---------------------------------------------------------------------------
# manager.py — PositionManager: daily trade management orchestrator
#
# Responsibilities:
#   - For each open position, run the daily EOD management cycle by delegating to
#     the SHARED per-bar engine — walk_forward.driver.advance_one_bar(), which
#     drives SimPositionManager.evaluate().  This is the exact same code the
#     walk-forward simulator and the Report Generator run, so live management
#     reproduces what every backtest validated (trail, time-exit, gap-aware stop
#     fills, and the per-position MACD drawdown protection).  This module's job is
#     to FEED that engine (load the bar, regime, signal queue) and PERSIST its
#     decision to risk.db + fire Telegram notifications — not to re-implement the
#     trade-management logic.
#   - Compute the benchmark MACD regime once per batch (_benchmark_regime_red),
#     the trigger for the per-position protection.
#   - Support CLI fallback for manual exit recording (PM-14):
#       close_manual(ticker, close_price, note)
#   - Submit stub stop orders to IBKR (Phase 1: log only; Phase 2: API call)
#   - Detect externally-closed positions via ib_insync (Phase 2 stub)
#
# Why the shared engine:
#   The trade-management logic must never diverge between simulation and live.
#   Keeping one implementation (the driver) means a change validated in a WF run
#   is automatically the live behaviour — see the feedback_wf_live_sync note.
#
# Phase 1 constraints:
#   - No IBKR connectivity: _submit_stop_order() logs instead of calling TWS
#   - No real-time price feed: uses latest close from Parquet cache (yesterday's
#     close for an EOD run, which is the correct input for swing trading)
#   - _detect_manual_exits() is a no-op stub — CLI close is the fallback (PM-14)
#   - State is stateless across runs by design: the MACD protection decides from
#     today's data only (no profit-at-flip "grandfathering"), so no per-episode
#     state needs persisting between daily batches.
#
# Operating mode:
#   run_eod() is a batch function: processes every open position once per day
#   and exits.  It is intended to be called after the daily data fetch has
#   completed so the Parquet cache reflects the previous session's closes.
#
# Pipeline position:
#   Signal Engine → Sim/Order Executor → risk.db
#                                             ↓
#                                     Position Manager (this module)
#                                             ↓
#                               Updated stop_price / closed positions in risk.db
# ---------------------------------------------------------------------------

import os
from datetime import datetime, timezone
from logging import Logger
from pathlib import Path
from typing import Optional

import pandas as pd

from signal_engine import indicators
from risk_layer import state as rl_state
from walk_forward import driver
from walk_forward.sim_pm import SimPositionManager

from utils import pm_math as pm
from . import state as pm_state
from . import notify


class PositionManager:
    """Daily trade manager: ATR trailing stops, time-based exit, manual close.

    Typical call sequence:
        pm = PositionManager(config, logger)
        pm.run_eod()                          # once per day, after data fetch

        # CLI fallback for manual exits:
        pm.close_manual("ASML.AS", 72.50, note="closed early — earnings risk")
    """

    def __init__(self, config: dict, logger: Logger) -> None:
        self._logger = logger
        self._config = config

        # --- Config sections ---
        pm_cfg = config["position_manager"]
        self._atr_period: int = int(pm_cfg["atr_period"])               # default 14

        self._tob_pct: float = float(config["costs"]["tob_pct"])         # 0.35
        self._risk_db: str = config["risk"]["db_path"]
        self._signals_db: str = config["signal_engine"]["db_path"]
        self._cache_dir: str = config.get("data_fetcher", {}).get("cache_dir", "./cache")

        # Phase 1 stub: portfolio value from config (Phase 2: IBKR reqAccountSummary)
        self._portfolio_value: float = float(config["risk"]["portfolio_value_stub"])

        # Shared trade-management engine — the SAME SimPositionManager.evaluate()
        # the walk-forward simulator and the Report Generator drive (via
        # walk_forward.driver.advance_one_bar).  Using it here means the live bot
        # reproduces exactly what every backtest validated: trail, time-exit, and
        # the per-position MACD protection all come from one code path.
        self._sim = SimPositionManager(config)

        # Benchmark MACD regime — the per-position protection trigger.  Same
        # signal and params the SignalEngine uses to gate entries (macd_regime_*).
        se = config["signal_engine"]
        self._benchmark: str = se["benchmark"]
        self._macd_protect_enabled: bool = bool(pm_cfg.get("macd_protect_enabled", False))
        self._macd_regime_fast: int = int(se.get("macd_regime_fast", 3))
        self._macd_regime_slow: int = int(se.get("macd_regime_slow", 21))
        self._macd_regime_signal: int = int(se.get("macd_regime_signal", 3))
        self._macd_regime_confirm_days: int = int(se.get("macd_regime_confirm_days", 1))

        # Telegram: notifications enabled only when both fields are non-empty
        notif = config.get("notifications", {})
        self._bot_token: str = notif.get("telegram_bot_token", "") or ""
        self._chat_id: str = notif.get("telegram_chat_id", "") or ""
        self._notify_enabled: bool = bool(self._bot_token and self._chat_id)

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    def run_eod(self) -> None:
        """Process all open positions in one daily EOD batch.

        Loads open positions from risk.db, then runs the full management
        cycle for each one.  Positions for which the Parquet cache is missing
        or too short are skipped with a warning — they will be re-evaluated
        on the next run when data is available.

        Call this once per trading day after the DataFetcher has updated the
        Parquet cache with the latest closes.
        """
        positions = rl_state.get_open_positions(self._risk_db)
        if not positions:
            self._logger.info({"event": "eod_run_complete", "open_positions": 0})
            return

        self._logger.info({
            "event": "eod_run_started",
            "open_positions": len(positions),
        })

        # Batch-level inputs, computed once for every position today:
        #   regime_red   — benchmark MACD regime (per-position protection trigger)
        #   signal_queue — pending signals; only its length matters (time-exit
        #                  gate fires only when there is an opportunity cost).
        regime_red = self._benchmark_regime_red()
        signal_queue = [None] * pm_state.count_pending_signals(self._signals_db)

        for pos in positions:
            try:
                self._process_position(pos, positions, signal_queue, regime_red)
            except Exception as exc:
                # A crash on one position must not abort all others.
                # The exception is logged with the position context for debugging.
                self._logger.warning({
                    "event": "position_processing_error",
                    "ticker": pos.get("ticker"),
                    "error": str(exc),
                })

        self._logger.info({
            "event": "eod_run_complete",
            "open_positions": len(positions),
        })

    def close_manual(
        self,
        ticker: str,
        close_price: float,
        note: Optional[str] = None,
    ) -> bool:
        """Record a manually-executed position close from the CLI (PM-14).

        Used when the user closes a position directly via the IBKR platform
        and the automatic detection (Phase 2) is not yet available, or when
        the bot was offline at the time of the close.

        Returns True if the position was found and closed; False otherwise.
        """
        result = pm_state.close_position_full(
            ticker=ticker,
            close_price=close_price,
            reason="manual",
            tob_pct=self._tob_pct,
            bot_initiated=False,
            db_path=self._risk_db,
            exit_note=note,
        )
        if result is None:
            self._logger.warning({
                "event": "manual_close_not_found",
                "ticker": ticker,
                "close_price": close_price,
            })
            return False

        self._logger.info({
            "event": "position_closed",
            "ticker": ticker,
            "close_price": close_price,
            "reason": "manual",
            "bot_initiated": False,
            "gross_pnl": result["gross_pnl"],
            "net_pnl": result["net_pnl"],
            "exit_commission": result["exit_commission"],
            "exit_note": note,
        })

        if self._notify_enabled:
            notify.send_manual_exit(
                ticker=ticker,
                close_price=close_price,
                net_pnl=result["net_pnl"],
                source="cli",
                bot_token=self._bot_token,
                chat_id=self._chat_id,
                logger=self._logger,
            )

        return True

    # -----------------------------------------------------------------------
    # Per-position EOD management cycle
    # -----------------------------------------------------------------------

    def _process_position(
        self,
        pos: dict,
        all_open_positions: list,
        signal_queue: list,
        regime_red: bool,
    ) -> None:
        """Advance one open position by one EOD bar via the shared driver.

        The decision logic — peak update, ATR, trail trigger/advance, time-exit,
        and the per-position MACD protection — is the SAME
        driver.advance_one_bar()/SimPositionManager.evaluate() the walk-forward
        simulator and the Report Generator drive.  This method only PERSISTS the
        driver's decision to risk.db and fires Telegram notifications, so live
        management can never drift from what we validate in backtest.
        """
        ticker = pos["ticker"]

        # Need at least atr_period + 1 bars for a meaningful ATR; skip & retry
        # next run if the cache is missing or too short.
        df = self._load_ohlcv(ticker)
        if df is None or len(df) < self._atr_period + 1:
            self._logger.warning({
                "event": "ohlcv_unavailable",
                "ticker": ticker,
                "reason": "cache_missing_or_too_short",
            })
            return

        current_price = float(df["close"].iloc[-1])
        entry_date = self._parse_date(pos["opened_at"])
        trading_days = self._count_trading_days_since_open(entry_date, df)
        old_stop = float(pos["stop_price"])

        # One shared per-bar evaluation (mutates pos['peak_price'] in memory).
        advance = driver.advance_one_bar(
            sim=self._sim,
            position=pos,
            df=df,
            config=self._config,
            atr_period=self._atr_period,
            signal_queue=signal_queue,
            all_open_positions=all_open_positions,
            trading_days=trading_days,
            regime_red=regime_red,
        )
        result = advance.result

        # Persist a new running-peak high (driver advanced it in-memory).
        if advance.peak_updated:
            pm_state.update_peak_price(ticker, current_price, self._risk_db)
            self._logger.info({
                "event": "peak_price_updated",
                "ticker": ticker,
                "new_peak": current_price,
            })

        # -------------------------------------------------------------------
        # Exit — persist the close (any reason: stop_hit / trail_stop /
        # time_exit / macd_exit) and notify.
        # -------------------------------------------------------------------
        if result.closed:
            closed = pm_state.close_position_full(
                ticker=ticker,
                close_price=result.exit_price,
                reason=result.exit_reason,
                tob_pct=self._tob_pct,
                bot_initiated=True,
                db_path=self._risk_db,
            )
            if closed is None:
                self._logger.warning({
                    "event": "close_missed",
                    "ticker": ticker,
                    "note": "no open position found at close time",
                })
                return
            self._logger.info({
                "event": "position_closed",
                "ticker": ticker,
                "close_price": result.exit_price,
                "reason": result.exit_reason,
                "bot_initiated": True,
                "trading_days": trading_days,
                "gross_pnl": closed["gross_pnl"],
                "net_pnl": closed["net_pnl"],
                "exit_commission": closed["exit_commission"],
                "gap_filled": result.gap_filled,
            })
            if self._notify_enabled:
                notify.send_position_exit(
                    ticker=ticker,
                    close_price=result.exit_price,
                    reason=result.exit_reason,
                    gross_pnl=closed["gross_pnl"],
                    net_pnl=closed["net_pnl"],
                    bot_token=self._bot_token,
                    chat_id=self._chat_id,
                    logger=self._logger,
                )
            return

        # -------------------------------------------------------------------
        # No exit — persist a raised stop and/or trail activation (stop only
        # ever moves up; the driver already enforced that).
        # -------------------------------------------------------------------
        new_stop = result.new_stop
        if new_stop > old_stop:
            new_rps = float(pos["entry_price"]) - new_stop
            new_risk_amount = max(0.0, int(pos["shares"]) * new_rps)
            pm_state.update_position_stop(ticker, new_stop, new_rps, new_risk_amount, self._risk_db)
            self._submit_stop_order(ticker, new_stop)

        running_high = float(pos.get("peak_price") or current_price)
        if result.trail_activated:
            pm_state.activate_trail(ticker, current_price, self._risk_db)
            self._logger.info({
                "event": "trail_activated",
                "ticker": ticker,
                "trigger_price": current_price,
                "new_stop": new_stop,
                "running_high": running_high,
            })
            if self._notify_enabled:
                atr_pct = (advance.atr_value / current_price * 100.0) if current_price else 0.0
                buckets = self._config["position_manager"]["atr_buckets"]
                bucket = pm.classify_volatility_bucket(
                    atr_pct,
                    float(buckets["low_threshold_pct"]),
                    float(buckets["high_threshold_pct"]),
                )
                notify.send_trail_activated(
                    ticker=ticker,
                    entry_price=float(pos["entry_price"]),
                    cost_floor=pm.cost_floor(float(pos["entry_price"]), int(pos["shares"]), self._tob_pct),
                    new_stop=new_stop,
                    current_price=current_price,
                    bucket=bucket,
                    atr_pct=atr_pct,
                    bot_token=self._bot_token,
                    chat_id=self._chat_id,
                    logger=self._logger,
                )
        elif new_stop > old_stop:
            self._logger.info({
                "event": "trail_updated",
                "ticker": ticker,
                "old_stop": old_stop,
                "new_stop": new_stop,
                "running_high": running_high,
            })
            if self._notify_enabled:
                notify.send_trail_updated(
                    ticker=ticker,
                    old_stop=old_stop,
                    new_stop=new_stop,
                    running_high=running_high,
                    atr_trail_level=new_stop,
                    bot_token=self._bot_token,
                    chat_id=self._chat_id,
                    logger=self._logger,
                )

    # -----------------------------------------------------------------------
    # Benchmark regime (per-position MACD protection trigger)
    # -----------------------------------------------------------------------

    def _benchmark_regime_red(self) -> bool:
        """True when the benchmark MACD regime is red today.

        This is the trigger for the per-position MACD protection inside the
        shared driver.  It uses the same daily-low MACD signal and macd_regime_*
        params the SignalEngine uses to gate entries, so the live entry-halt and
        the live exit-protection react to one consistent benchmark regime.
        Returns False when protection is disabled or the benchmark cache is too
        short to compute the signal.
        """
        if not self._macd_protect_enabled:
            return False
        bench = self._load_ohlcv(self._benchmark)
        if bench is None or len(bench) < self._macd_regime_slow + self._macd_regime_signal:
            return False
        signal_line = indicators.macd_low_signal(
            bench,
            self._macd_regime_fast,
            self._macd_regime_slow,
            self._macd_regime_signal,
        )
        return indicators.sustained_negative(signal_line, self._macd_regime_confirm_days)

    # -----------------------------------------------------------------------
    # OHLCV helpers
    # -----------------------------------------------------------------------

    def _load_ohlcv(self, ticker: str) -> Optional[pd.DataFrame]:
        """Load the Parquet cache for a ticker.

        Returns a DataFrame with a DatetimeIndex named 'date' and lowercase
        OHLCV columns, or None if the cache file does not exist.

        Replicates the same path-sanitization logic as data_fetcher/cache.py
        (_cache_path): tickers with special characters (^ / :) have those
        characters replaced with underscores so the filename is valid on all
        operating systems.
        """
        safe = ticker.replace("^", "_").replace("/", "_").replace(":", "_")
        path = Path(self._cache_dir) / f"{safe}.parquet"
        if not path.exists():
            return None
        try:
            return pd.read_parquet(path)
        except Exception as exc:
            self._logger.warning({
                "event": "ohlcv_load_error",
                "ticker": ticker,
                "path": str(path),
                "error": str(exc),
            })
            return None

    @staticmethod
    def _count_trading_days_since_open(
        entry_date: "datetime.date",
        df: pd.DataFrame,
    ) -> int:
        """Count distinct trading days in the OHLCV history on or after entry_date.

        Uses the DatetimeIndex from the Parquet cache — each row is one
        trading day, so counting rows since the entry date gives the number
        of trading sessions the position has been open.

        This is more accurate than calendar-day arithmetic because it
        automatically accounts for weekends and market holidays without
        requiring a separate trading-calendar library.
        """
        if df.index.tz is not None:
            # Normalise to tz-naive for comparison with entry_date
            idx_dates = df.index.tz_localize(None).normalize()
        else:
            idx_dates = df.index.normalize()
        entry_dt = pd.Timestamp(entry_date)
        return int((idx_dates >= entry_dt).sum())

    # -----------------------------------------------------------------------
    # Phase 2 stubs
    # -----------------------------------------------------------------------

    def _submit_stop_order(self, ticker: str, stop_price: float) -> None:
        """Submit or modify a stop order via IBKR TWS (Phase 1: log only).

        Phase 1 — stub: logs the intended order so the operator can manually
        place or adjust the stop if needed.  The stop is tracked in risk.db
        regardless; the IBKR stop is for automatic execution if the bot is
        offline when the stop triggers.

        Phase 2 — implementation:
            Use ib_insync to place a STP order (or modify the existing one
            if stop_order_id is stored on the position row):
                contract = ib.qualifyContracts(Stock(ticker, ...))[0]
                order = Order(action='SELL', orderType='STP',
                              totalQuantity=shares, auxPrice=stop_price)
                trade = ib.placeOrder(contract, order)
            Store trade.order.orderId in risk_positions for future modifications.
        """
        self._logger.info({
            "event": "stop_order_stub",
            "ticker": ticker,
            "stop_price": stop_price,
            "note": "Phase 1: stop tracked in DB only; submit to IBKR manually or via Phase 2",
        })

    def _detect_manual_exits(self) -> None:
        """Detect positions closed externally via the IBKR platform (Phase 2).

        Phase 1 — stub: no-op.  Manual exits must be recorded via the CLI
        fallback (PM-14): `python -m position_manager close TICKER PRICE`.

        Phase 2 — implementation:
            Subscribe to ib.positionEvent (fires on any account position change).
            For each event, check whether the affected instrument has an open
            row in risk_positions.  If the IBKR position is 0 shares but the
            DB shows 'open', the position was closed outside the bot — record
            it as exit_reason='manual', bot_initiated=False, using the fill
            price from the ib.fills() report.
        """

    # -----------------------------------------------------------------------
    # Utility
    # -----------------------------------------------------------------------

    @staticmethod
    def _parse_date(iso_str: str) -> "datetime.date":
        """Parse an ISO-8601 UTC string from the DB and return the date part."""
        dt = datetime.fromisoformat(iso_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.date()

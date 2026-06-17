# ---------------------------------------------------------------------------
# replay.py — Reconstruct the trailing-stop progression for a trade's chart
#
# The position schemas store only the FINAL stop, never the day-by-day trail
# path, yet RG-02 requires the chart to show "trail stop progression".  The
# path is therefore reconstructed by replaying the trade over its cached OHLCV
# bars — and crucially, the replay drives the very same walk_forward.driver
# helper the simulator uses.  There is exactly one trail implementation; the
# chart can never disagree with what the simulation (or live PM) actually did.
#
# What is reconstructed:
#   - trail_stops      : the active stop in force on each trading day, entry→exit
#   - trail_trigger    : the date/price where the 1.5R trail first activated
#   - peak_close       : running highest close (what the trail keys off)
#   - peak_high        : highest intraday high reached (the "all-time high" RG-02
#                        annotation)
#   - cost_floor       : the break-even floor line (entry + 2× TOB)
#   - window_df        : the OHLCV slice to plot, padded by chart_context_bars
#                        before entry and after exit
#
# Pure computation: reads the Parquet cache, writes nothing.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from data_fetcher import cache as real_cache
from signal_engine import indicators as ind
from utils import pm_math as pm
from walk_forward import driver
from walk_forward.sim_pm import SimPositionManager

from .loader import Trade


@dataclass
class ReplayResult:
    """Reconstructed chart inputs for one trade."""

    window_df: pd.DataFrame                 # OHLCV slice to plot (with context bars)
    trail_dates: list = field(default_factory=list)   # trading days entry→exit
    trail_stops: list = field(default_factory=list)   # active stop on each of those days
    peak_series: list = field(default_factory=list)   # running peak close per day (band top)
    atr_trail_series: list = field(default_factory=list)  # peak − mult×ATR per day (band bottom)
    initial_stop: float = 0.0
    final_stop: float = 0.0
    cost_floor: float = 0.0
    peak_close: float = 0.0
    peak_high: float = 0.0
    peak_high_date: Optional[pd.Timestamp] = None
    trail_triggered: bool = False
    trail_trigger_date: Optional[pd.Timestamp] = None
    trail_trigger_price: Optional[float] = None
    hold_trading_days: int = 0              # bars held, entry→exit inclusive
    # MACD (fast/slow/signal on daily LOW) over the chart window — bottom panel
    macd_line: Optional[pd.Series] = None
    macd_signal: Optional[pd.Series] = None


def replay_trade(trade: Trade, config: dict) -> ReplayResult:
    """Replay one trade over cached OHLCV to reconstruct its trail and peaks."""
    cache_dir = config["data_fetcher"]["cache_dir"]
    atr_period = int(config["position_manager"]["atr_period"])
    tob_pct = float(config["costs"]["tob_pct"])
    context_bars = int(config["reporting"]["chart_context_bars"])
    atr_buckets = config["position_manager"]["atr_buckets"]
    low_th = float(atr_buckets["low_threshold_pct"])
    high_th = float(atr_buckets["high_threshold_pct"])

    df = real_cache.load(trade.ticker, cache_dir)
    if df is None or df.empty:
        raise ValueError(
            f"No cached OHLCV for {trade.ticker}; cannot build chart. "
            f"Run the Data Fetcher first."
        )

    entry_ts = pd.Timestamp(trade.entry_date)
    # Open trades replay up to the last available bar.
    exit_ts = pd.Timestamp(trade.exit_date) if trade.exit_date else df.index.max()

    # --- Build the working position dict the driver/SimPM expect ---
    # stop_price is the INITIAL stop (loader recovers it from immutable fields).
    entry_price = float(trade.entry_price)
    shares = int(trade.shares)
    pos = {
        "ticker": trade.ticker,
        "entry_price": entry_price,
        "stop_price": float(trade.stop_price),
        "shares": shares,
        "risk_per_share": float(trade.risk_per_share),
        "risk_amount": float(trade.risk_amount),
        "trail_triggered": 0,
        "peak_price": float(trade.fill_price or entry_price),
        "fill_price": float(trade.fill_price or entry_price),
    }

    sim = SimPositionManager(config)

    # --- Walk every trading bar from entry to exit, collecting the active stop ---
    trade_mask = (df.index >= entry_ts) & (df.index <= exit_ts)
    trade_dates = list(df.index[trade_mask])

    trail_dates: list = []
    trail_stops: list = []
    peak_series: list = []
    atr_trail_series: list = []
    trigger_date: Optional[pd.Timestamp] = None
    trigger_price: Optional[float] = None

    for i, d in enumerate(trade_dates):
        sub = df.loc[:d]
        if len(sub) < atr_period + 1:
            # Not enough history to compute ATR; hold the current stop.
            trail_dates.append(d)
            trail_stops.append(pos["stop_price"])
            peak_series.append(pos["peak_price"])
            atr_trail_series.append(pos["stop_price"])
            continue

        # signal_queue=[] → time-exit can never fire, so the replay only ever
        # advances the trail; the true exit is taken from the DB, not here.
        advance = driver.advance_one_bar(
            sim=sim,
            position=pos,
            df=sub,
            config=config,
            atr_period=atr_period,
            signal_queue=[],
            all_open_positions=[pos],
            trading_days=i + 1,
        )
        result = advance.result
        if not result.closed:
            if result.new_stop > pos["stop_price"]:
                pos["stop_price"] = result.new_stop
            if result.trail_activated and trigger_date is None:
                trigger_date = d
                trigger_price = float(df.loc[d, "close"])
                pos["trail_triggered"] = 1

        # Raw ATR trail envelope for the band: peak − multiplier×ATR, using the
        # same pm_math primitives the simulator uses (driver updated peak_price).
        close_d = float(df.loc[d, "close"])
        atr_d = advance.atr_value
        peak_d = float(pos["peak_price"])
        atr_pct = (atr_d / close_d * 100.0) if close_d else 0.0
        bucket = pm.classify_volatility_bucket(atr_pct, low_th, high_th)
        mult = pm.atr_multiplier(bucket, atr_buckets)
        atr_trail = pm.atr_trail_level(peak_d, atr_d, mult)

        trail_dates.append(d)
        trail_stops.append(pos["stop_price"])
        peak_series.append(peak_d)
        atr_trail_series.append(atr_trail)

    # --- Peaks over the holding window ---
    if trade_dates:
        highs = df.loc[trade_mask, "high"]
        peak_high = float(highs.max())
        peak_high_date = highs.idxmax()
    else:
        peak_high = entry_price
        peak_high_date = entry_ts

    # --- Chart window: pad the trade with context bars on each side ---
    start_i = max(0, df.index.searchsorted(entry_ts) - context_bars)
    end_i = min(len(df.index) - 1, df.index.searchsorted(exit_ts) + context_bars)
    window_df = df.iloc[start_i:end_i + 1]

    # MACD on the stock's daily LOW for the bottom panel (config-driven periods;
    # computed on full history so EMAs are warm, then sliced to the window).
    se = config["signal_engine"]
    macd_line, macd_signal, _ = ind.macd(
        df["low"],
        fast=int(se["macd_regime_fast"]),
        slow=int(se["macd_regime_slow"]),
        signal_period=int(se["macd_regime_signal"]),
    )
    macd_line = macd_line.reindex(window_df.index)
    macd_signal = macd_signal.reindex(window_df.index)

    return ReplayResult(
        window_df=window_df,
        trail_dates=trail_dates,
        trail_stops=trail_stops,
        peak_series=peak_series,
        atr_trail_series=atr_trail_series,
        initial_stop=float(trade.stop_price),
        final_stop=(trail_stops[-1] if trail_stops else float(trade.stop_price)),
        cost_floor=pm.cost_floor(entry_price, shares, tob_pct),
        peak_close=float(pos["peak_price"]),
        peak_high=peak_high,
        peak_high_date=peak_high_date,
        trail_triggered=bool(pos["trail_triggered"]),
        trail_trigger_date=trigger_date,
        trail_trigger_price=trigger_price,
        hold_trading_days=len(trade_dates),
        macd_line=macd_line,
        macd_signal=macd_signal,
    )

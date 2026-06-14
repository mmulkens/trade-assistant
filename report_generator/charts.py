# ---------------------------------------------------------------------------
# charts.py — Plotly annotated price chart for the per-trade diary (RG-01/RG-02)
#
# Builds a single candlestick figure annotated with everything RG-02 requires:
#   - entry marker and exit marker
#   - initial stop, cost-floor, and target horizontal levels
#   - the reconstructed trail-stop progression (stepped line) + trigger marker
#   - the all-time-high (peak) marker reached during the trade
#   - market-regime background shading over time (strong_bull / weak_bull / bear)
#
# The trail line and peaks come from replay.py (which drives the shared sim
# driver); regime is classified here from the benchmark, mirroring
# signal_engine.engine._market_regime so the diary agrees with what the engine
# would have seen on each day.
#
# Returns a plotly Figure; the diary decides how to embed it.
# ---------------------------------------------------------------------------

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from data_fetcher import cache as real_cache
from signal_engine import indicators as ind

from .loader import Trade
from .replay import ReplayResult

# Background tint per regime — low opacity so candles stay readable.
_REGIME_COLORS = {
    "strong_bull": "rgba(0, 170, 0, 0.06)",
    "weak_bull":   "rgba(230, 180, 0, 0.07)",
    "bear":        "rgba(220, 0, 0, 0.07)",
}


def _regime_series(index: pd.DatetimeIndex, config: dict) -> pd.Series:
    """Classify the market regime for each date in `index`.

    Mirrors signal_engine.engine._market_regime exactly (same EMAs, same
    thresholds, same precedence) so the diary's shading matches the regime the
    engine acted on.  Returns a Series of regime strings aligned to `index`;
    empty if the benchmark cache is unavailable.
    """
    se = config["signal_engine"]
    if not se.get("regime_filter", True):
        return pd.Series("strong_bull", index=index)

    cache_dir = config["data_fetcher"]["cache_dir"]
    bench = real_cache.load(se["benchmark"], cache_dir)
    if bench is None or bench.empty:
        return pd.Series(dtype=object)

    close = bench["close"]
    ema_primary = ind.ema(close, int(se["regime_ema_primary"]))
    ema_secondary = ind.ema(close, int(se["regime_ema_secondary"]))

    # Vectorized classification (mirrors engine._market_regime precedence):
    #   close < primary            → bear
    #   primary <= close < second  → weak_bull
    #   close >= secondary         → strong_bull
    import numpy as np
    regime = pd.Series(
        np.where(close < ema_primary, "bear",
                 np.where(close < ema_secondary, "weak_bull", "strong_bull")),
        index=close.index,
    )
    # Align benchmark calendar to the chart's trading days (forward-fill gaps).
    return regime.reindex(index, method="ffill")


def _add_regime_shading(fig: go.Figure, index: pd.DatetimeIndex, config: dict) -> None:
    """Add one low-opacity vrect per contiguous run of the same regime."""
    regime = _regime_series(index, config)
    if regime.empty or regime.isna().all():
        return

    # Collapse consecutive equal values into (start, end, regime) segments so we
    # add a handful of rectangles rather than one per bar.
    seg_start = index[0]
    prev = regime.iloc[0]
    for i in range(1, len(index)):
        cur = regime.iloc[i]
        if cur != prev:
            color = _REGIME_COLORS.get(prev)
            if color:
                fig.add_vrect(x0=seg_start, x1=index[i], fillcolor=color,
                              line_width=0, layer="below")
            seg_start = index[i]
            prev = cur
    color = _REGIME_COLORS.get(prev)
    if color:
        fig.add_vrect(x0=seg_start, x1=index[-1], fillcolor=color,
                      line_width=0, layer="below")


def build_figure(trade: Trade, rep: ReplayResult, config: dict) -> go.Figure:
    """Build the annotated per-trade candlestick figure."""
    df = rep.window_df
    fig = go.Figure()

    # Regime shading first so it sits beneath everything else.
    _add_regime_shading(fig, df.index, config)

    # --- Candlesticks ---
    fig.add_trace(go.Candlestick(
        x=df.index, open=df["open"], high=df["high"], low=df["low"], close=df["close"],
        name=trade.ticker, increasing_line_color="#26a69a", decreasing_line_color="#ef5350",
    ))

    # --- Trail-stop progression (stepped) ---
    if rep.trail_dates:
        fig.add_trace(go.Scatter(
            x=rep.trail_dates, y=rep.trail_stops, mode="lines",
            line=dict(color="#ff9800", width=1.6, shape="hv"), name="Trail stop",
        ))

    # --- Horizontal reference levels ---
    fig.add_hline(y=rep.initial_stop, line=dict(color="#d32f2f", width=1, dash="dash"),
                  annotation_text="initial stop", annotation_position="right")
    fig.add_hline(y=rep.cost_floor, line=dict(color="#9c27b0", width=1, dash="dot"),
                  annotation_text="cost floor", annotation_position="right")
    if trade.target_price:
        fig.add_hline(y=trade.target_price, line=dict(color="#2e7d32", width=1, dash="dash"),
                      annotation_text="target", annotation_position="right")

    # --- Entry marker ---
    fig.add_trace(go.Scatter(
        x=[pd.Timestamp(trade.entry_date)], y=[trade.entry_price], mode="markers",
        marker=dict(symbol="triangle-up", size=13, color="#1976d2"),
        name="Entry", hovertext=[f"Entry {trade.entry_price:.2f}"],
    ))

    # --- Exit marker (colour by outcome) ---
    if trade.is_closed and trade.exit_price is not None:
        win = (trade.net_pnl or 0) >= 0
        fig.add_trace(go.Scatter(
            x=[pd.Timestamp(trade.exit_date)], y=[trade.exit_price], mode="markers",
            marker=dict(symbol="triangle-down", size=13,
                        color="#2e7d32" if win else "#c62828"),
            name="Exit", hovertext=[f"Exit {trade.exit_price:.2f} ({trade.exit_reason})"],
        ))

    # --- Trail trigger marker ---
    if rep.trail_triggered and rep.trail_trigger_date is not None:
        fig.add_trace(go.Scatter(
            x=[rep.trail_trigger_date], y=[rep.trail_trigger_price], mode="markers",
            marker=dict(symbol="diamond", size=10, color="#ff9800"),
            name="Trail triggered",
        ))

    # --- Peak (all-time high during trade) marker ---
    fig.add_trace(go.Scatter(
        x=[rep.peak_high_date], y=[rep.peak_high], mode="markers",
        marker=dict(symbol="star", size=11, color="#fbc02d"),
        name="Peak high",
    ))

    fig.update_layout(
        title=f"{trade.ticker} — {trade.entry_date} → {trade.exit_date or 'open'}",
        xaxis_rangeslider_visible=False,
        template="plotly_white",
        height=600,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=40, r=80, t=70, b=40),
    )
    return fig

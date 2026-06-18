# ---------------------------------------------------------------------------
# equity.py — Overview charts for the trade book (RG portfolio/book reports)
#
# Builds the figures that sit on the run overview page:
#   - build_overview_figure : 3-panel shared-x figure
#       row 1  portfolio equity curve + entry/exit markers + regime shading
#              + normalized buy-&-hold benchmark overlay
#       row 2  drawdown / underwater curve
#       row 3  benchmark (^GSPC) price with its own regime shading — ties the
#              red/amber/green regime bands to the index that produces them
#   - build_r_histogram     : distribution of trade R multiples
#   - build_monthly_pnl     : net P&L per calendar month
#
# Equity comes from wf_equity_curve (sim) or, for live, a synthetic curve is not
# available — the book command targets a run, so this is sim-oriented. Regime
# shading reuses charts._regime_series so every chart agrees on the regime.
# Pure: reads SQLite + Parquet cache, returns plotly Figures.
# ---------------------------------------------------------------------------

from __future__ import annotations

from typing import Optional

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from data_fetcher import cache as real_cache
from signal_engine import indicators as ind

from . import charts
from .loader import Trade


def _benchmark_df(config: dict) -> Optional[pd.DataFrame]:
    se = config["signal_engine"]
    df = real_cache.load(se["benchmark"], config["data_fetcher"]["cache_dir"])
    if df is None or df.empty:
        return None
    return df


def build_overview_figure(
    config: dict, equity: list[dict], closed: list[Trade], pstart: float,
) -> go.Figure:
    """Equity curve + drawdown + benchmark, all regime-shaded and marked up."""
    dates = pd.to_datetime([e["date"] for e in equity])
    values = pd.Series([float(e["portfolio_value"]) for e in equity], index=dates)

    se = config["signal_engine"]
    macd_title = (f"Benchmark Market Regime — MACD signal ({se['macd_regime_fast']}/"
                  f"{se['macd_regime_slow']}/{se['macd_regime_signal']} on low)")
    fig = make_subplots(
        rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.05,
        row_heights=[0.54, 0.20, 0.26],
        subplot_titles=("Equity curve", "Drawdown", macd_title),
    )
    # Regime shading is applied at the END (plotly only attaches row-targeted
    # shapes to axes that already have a trace).

    # --- Row 1: equity curve ---
    fig.add_trace(go.Scatter(
        x=dates, y=values.values, mode="lines", name="Portfolio",
        line=dict(color="#1976d2", width=2),
    ), row=1, col=1)

    # Normalized buy-&-hold benchmark overlay (same start capital).
    bench_df = _benchmark_df(config)
    if bench_df is not None:
        bench_w = bench_df["close"].reindex(dates, method="ffill")
        if bench_w.notna().any():
            base = bench_w.dropna().iloc[0]
            bench_norm = bench_w / base * pstart
            fig.add_trace(go.Scatter(
                x=dates, y=bench_norm.values, mode="lines", name="Buy & hold (norm.)",
                line=dict(color="#90a4ae", width=1.3, dash="dash"),
            ), row=1, col=1)

    # Entry / exit markers placed on the equity curve at their dates.
    val_by_date = {d.normalize(): v for d, v in values.items()}

    def _eq_at(date_str: str) -> Optional[float]:
        ts = pd.Timestamp(date_str).normalize()
        if ts in val_by_date:
            return val_by_date[ts]
        prior = values[values.index <= ts]
        return float(prior.iloc[-1]) if len(prior) else None

    ex, ey, eh = [], [], []
    xx, xy, xh, xc = [], [], [], []
    for t in closed:
        ev = _eq_at(t.entry_date)
        if ev is not None:
            ex.append(pd.Timestamp(t.entry_date)); ey.append(ev)
            eh.append(f"{t.ticker} entry {t.entry_date}")
        if t.exit_date:
            xv = _eq_at(t.exit_date)
            if xv is not None:
                xx.append(pd.Timestamp(t.exit_date)); xy.append(xv)
                win = (t.net_pnl or 0) >= 0
                xc.append("#2e7d32" if win else "#c62828")
                xh.append(f"{t.ticker} exit {t.exit_date} · {t.exit_reason} · "
                          f"{'+' if (t.net_pnl or 0)>=0 else ''}{(t.net_pnl or 0):,.0f}")

    if ex:
        fig.add_trace(go.Scatter(
            x=ex, y=ey, mode="markers", name="Entry",
            marker=dict(symbol="triangle-up", size=8, color="#1976d2", opacity=0.7),
            hovertext=eh, hoverinfo="text",
        ), row=1, col=1)
    if xx:
        fig.add_trace(go.Scatter(
            x=xx, y=xy, mode="markers", name="Exit",
            marker=dict(symbol="triangle-down", size=8, color=xc, opacity=0.85),
            hovertext=xh, hoverinfo="text",
        ), row=1, col=1)

    # --- Row 2: drawdown / underwater (clean line, no fill) ---
    peak = values.cummax()
    dd = (values - peak) / peak * 100.0
    fig.add_trace(go.Scatter(
        x=dates, y=dd.values, mode="lines", name="Drawdown",
        line=dict(color="#c62828", width=1.6),
    ), row=2, col=1)

    # --- Row 3: benchmark Market Regime — MACD signal on benchmark daily low ---
    # Signal line only (the regime-gate trigger); orange shading marks the
    # "red light" stretches where the signal is < 0 (new entries halted).
    if bench_df is not None:
        ms = ind.macd_low_signal(
            bench_df, fast=int(se["macd_regime_fast"]),
            slow=int(se["macd_regime_slow"]), signal_period=int(se["macd_regime_signal"]),
        ).reindex(dates, method="ffill")
        # Trace first so the row-3 axis exists, then shading + zero line.
        fig.add_trace(go.Scatter(
            x=dates, y=ms.values, mode="lines", name="MACD signal (red if <0)",
            line=dict(color="#ef6c00", width=2.0),
        ), row=3, col=1)
        _shade_below_zero(fig, dates, ms, row=3)
        fig.add_hline(y=0, line=dict(color="#bbbbbb", width=1), row=3, col=1, layer="below")

    # Regime shading LAST — all rows now have a trace.
    _add_regime_all(fig, dates, config)

    fig.update_layout(
        template="plotly_white", height=820,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=50, r=30, t=60, b=40),
    )
    fig.update_yaxes(title_text="€", row=1, col=1)
    fig.update_yaxes(title_text="%", row=2, col=1)
    fig.update_yaxes(title_text="MACD", row=3, col=1)
    return fig


def _add_regime_all(fig: go.Figure, dates: pd.DatetimeIndex, config: dict) -> None:
    charts._add_regime_shading(fig, dates, config, row="all", col=1)


# Orange we already use elsewhere (the per-trade ATR trail band).
_ORANGE_SHADE = "rgba(255,152,0,0.16)"


def _shade_below_zero(fig: go.Figure, dates: pd.DatetimeIndex, series: pd.Series,
                      row: int) -> None:
    """Shade contiguous stretches where `series` < 0 (the 'red light' periods)."""
    vals = series.values
    n = len(vals)
    i = 0
    while i < n:
        if pd.notna(vals[i]) and vals[i] < 0:
            j = i
            while j + 1 < n and pd.notna(vals[j + 1]) and vals[j + 1] < 0:
                j += 1
            fig.add_vrect(x0=dates[i], x1=dates[j], fillcolor=_ORANGE_SHADE,
                          line_width=0, layer="below", row=row, col=1)
            i = j + 1
        else:
            i += 1


# ---------------------------------------------------------------------------
# R-multiple distribution
# ---------------------------------------------------------------------------

_R_BIN_WIDTH = 0.5  # doc-standard bucket width


def build_r_histogram(closed: list[Trade]) -> go.Figure:
    """Histogram of realised net R multiples in fixed 0.2R-wide bins."""
    import math
    rs = [t.net_pnl / t.risk_amount for t in closed
          if t.net_pnl is not None and t.risk_amount]
    fig = go.Figure()
    if rs:
        lo = math.floor(min(rs) / _R_BIN_WIDTH) * _R_BIN_WIDTH
        hi = math.ceil(max(rs) / _R_BIN_WIDTH) * _R_BIN_WIDTH
        # Bin edges and centers
        n_bins = max(1, round((hi - lo) / _R_BIN_WIDTH))
        edges = [round(lo + i * _R_BIN_WIDTH, 4) for i in range(n_bins + 1)]
        centers, counts, colors = [], [], []
        for i in range(n_bins):
            left, right = edges[i], edges[i + 1]
            c = sum(1 for r in rs if (left <= r < right) or (i == n_bins - 1 and r == right))
            centers.append(round((left + right) / 2, 3))
            counts.append(c)
            colors.append("#2e7d32" if left >= 0 else "#c62828")
        fig.add_bar(x=centers, y=counts, marker_color=colors, width=_R_BIN_WIDTH * 0.9)
        fig.add_vline(x=0, line=dict(color="#888", width=1, dash="dot"))
    fig.update_layout(
        title=f"R-multiple distribution ({_R_BIN_WIDTH}R bins)", template="plotly_white",
        height=340, margin=dict(l=40, r=20, t=50, b=40),
        xaxis_title="R multiple (net)", yaxis_title="trades", showlegend=False,
        bargap=0.05,
    )
    return fig


def build_timeline(closed: list[Trade], config: dict) -> go.Figure:
    """Lane-packed swimlane timeline of trade durations.

    Non-overlapping trades share a horizontal lane (interval packing), so a run
    with ~8-10 concurrent positions collapses to ~that many lanes instead of one
    row per trade. Bars are green/red by outcome; regime shading sits behind.
    """
    import plotly.express as px

    trades = sorted([t for t in closed if t.exit_date],
                    key=lambda t: (t.entry_date, t.ticker))
    fig = go.Figure()
    if not trades:
        return fig

    lane_last: list = []   # last finish timestamp per lane
    recs = []
    for t in trades:
        start = pd.Timestamp(t.entry_date)
        finish = pd.Timestamp(t.exit_date)
        if finish <= start:
            finish = start + pd.Timedelta(days=1)  # keep a visible width
        lane = next((k for k, last in enumerate(lane_last) if last <= start), None)
        if lane is None:
            lane_last.append(finish); lane = len(lane_last) - 1
        else:
            lane_last[lane] = finish
        r = (t.net_pnl / t.risk_amount) if (t.net_pnl is not None and t.risk_amount) else 0.0
        recs.append(dict(
            Lane=f"L{lane + 1:02d}", Start=start, Finish=finish, Ticker=t.ticker,
            Outcome=("win" if (t.net_pnl or 0) >= 0 else "loss"),
            R=round(r, 2), Net=round(t.net_pnl or 0, 2), Reason=t.exit_reason or "",
        ))

    df = pd.DataFrame(recs)
    fig = px.timeline(
        df, x_start="Start", x_end="Finish", y="Lane", color="Outcome",
        color_discrete_map={"win": "#2e7d32", "loss": "#c62828"},
        hover_data=["R", "Net", "Reason"], text="Ticker",
        category_orders={"Lane": sorted(df["Lane"].unique())},
    )
    # Regime shading underneath, over the full timeline span.
    span = pd.date_range(df["Start"].min(), df["Finish"].max(), freq="D")
    charts._add_regime_shading(fig, span, config)
    fig.update_traces(textposition="inside", insidetextanchor="start",
                      textfont_size=9, marker_line_width=0, opacity=0.9)
    fig.update_yaxes(autorange="reversed", title=None)
    fig.update_layout(
        title="Trade timeline (packed lanes)", template="plotly_white",
        height=max(280, 70 + len(lane_last) * 34),
        margin=dict(l=50, r=20, t=50, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        bargap=0.25,
    )
    return fig


def build_monthly_pnl(closed: list[Trade]) -> go.Figure:
    """Bar chart of net P&L per calendar month (by exit date)."""
    by_month: dict[str, float] = {}
    for t in closed:
        if t.exit_date and t.net_pnl is not None:
            key = t.exit_date[:7]  # YYYY-MM
            by_month[key] = by_month.get(key, 0.0) + t.net_pnl
    months = sorted(by_month)
    vals = [round(by_month[m], 2) for m in months]
    colors = ["#2e7d32" if v >= 0 else "#c62828" for v in vals]
    fig = go.Figure(go.Bar(x=months, y=vals, marker_color=colors))
    fig.update_layout(
        title="Net P&L by month", template="plotly_white", height=320,
        margin=dict(l=50, r=20, t=50, b=40), yaxis_title="€ net", showlegend=False,
    )
    return fig

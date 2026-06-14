# ---------------------------------------------------------------------------
# portfolio.py — Portfolio summary report (RG-04)
#
# An on-demand snapshot of current state, rendered to HTML:
#   - Open positions: ticker, entry, current price, unrealised P&L, current
#     (trailed) stop, trail status
#   - Running portfolio risk: current open-risk %, proximity to the open-risk
#     ceiling (risk.max_open_risk_pct)
#   - Closed-trade stats: count, win rate, average net R, gross & net P&L
#     (current calendar year for live; whole run for sim)
#   - Daily loss-limit status (live only)
#
# Reads SQLite + Parquet cache only.  Current prices come from the latest close
# in the cache; the current stop and current risk per open position are recovered
# by replaying the trade (replay.py), so they reflect the real trailed stop, not
# the initial one.
# ---------------------------------------------------------------------------

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Optional

from data_fetcher import cache as real_cache
from risk_layer import state as rl_state

from . import loader
from . import replay
from .diary import _CSS, _money, _num, _esc, _row, _pnl_class
from .loader import Trade


# ---------------------------------------------------------------------------
# Pricing & per-position view
# ---------------------------------------------------------------------------

def _current_price(ticker: str, config: dict) -> Optional[float]:
    """Latest cached close for a ticker, or None if uncached."""
    df = real_cache.load(ticker, config["data_fetcher"]["cache_dir"])
    if df is None or df.empty:
        return None
    return float(df["close"].iloc[-1])


def _open_view(trade: Trade, config: dict) -> dict:
    """Build the display row + risk figures for one open position."""
    price = _current_price(trade.ticker, config)
    unrealised = ((price - trade.entry_price) * trade.shares) if price is not None else None

    # Replay to recover the CURRENT trailed stop and trail status.
    try:
        rep = replay.replay_trade(trade, config)
        current_stop = rep.final_stop
        trailing = rep.trail_triggered
    except ValueError:
        current_stop = trade.stop_price
        trailing = trade.trail_triggered

    # Current open risk = shares × (entry − current stop), floored at 0 (a stop
    # above entry means no capital is at risk on this position).
    current_risk = max(0.0, (trade.entry_price - current_stop) * trade.shares)

    return {
        "ticker": trade.ticker,
        "entry_date": trade.entry_date,
        "entry_price": trade.entry_price,
        "price": price,
        "unrealised": unrealised,
        "current_stop": current_stop,
        "trailing": trailing,
        "current_risk": current_risk,
    }


# ---------------------------------------------------------------------------
# Closed-trade statistics
# ---------------------------------------------------------------------------

def _closed_stats(trades: list[Trade]) -> dict:
    """Aggregate win rate / average R / P&L over a list of closed trades."""
    n = len(trades)
    wins = sum(1 for t in trades if (t.net_pnl or 0) >= 0)
    gross = sum((t.gross_pnl or 0.0) for t in trades)
    net = sum((t.net_pnl or 0.0) for t in trades)
    rs = [(t.net_pnl / t.risk_amount) for t in trades if t.net_pnl is not None and t.risk_amount]
    avg_r = (sum(rs) / len(rs)) if rs else None
    return {
        "count": n,
        "wins": wins,
        "win_rate": (wins / n * 100.0) if n else None,
        "gross": gross,
        "net": net,
        "avg_r": avg_r,
    }


# ---------------------------------------------------------------------------
# Portfolio value denominator
# ---------------------------------------------------------------------------

def _portfolio_value(config: dict, source: str, run_id: Optional[str]) -> float:
    """Best-available portfolio value for the open-risk % denominator."""
    if source == "live":
        # Phase 1 stub until IBKR net-liquidation is wired (RL-04).
        return float(config["risk"]["portfolio_value_stub"])
    # sim: latest equity-curve value for the run, else the run's start value.
    db_path = loader.db_path_for_source(config, "sim")
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT portfolio_value FROM wf_equity_curve WHERE run_id = ? "
            "ORDER BY date DESC LIMIT 1", (run_id,),
        ).fetchone()
        if row:
            return float(row[0])
        row = conn.execute(
            "SELECT portfolio_start FROM wf_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
    return float(row[0]) if row else float(config["risk"]["portfolio_value_stub"])


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------

def _open_table(views: list[dict]) -> str:
    if not views:
        return "<p>No open positions.</p>"
    head = ("<tr><th>Ticker</th><th>Entry</th><th>Entry €</th><th>Now €</th>"
            "<th>Unrealised</th><th>Stop €</th><th>Trail</th><th>Risk €</th></tr>")
    body = ""
    for v in views:
        body += (
            f'<tr><td style="text-align:left">{_esc(v["ticker"])}</td>'
            f'<td style="text-align:left">{_esc(v["entry_date"])}</td>'
            f'<td>{_num(v["entry_price"])}</td>'
            f'<td>{_num(v["price"])}</td>'
            f'<td class="{_pnl_class(v["unrealised"])}">{_money(v["unrealised"])}</td>'
            f'<td>{_num(v["current_stop"])}</td>'
            f'<td>{"yes" if v["trailing"] else "no"}</td>'
            f'<td>{_money(v["current_risk"])}</td></tr>'
        )
    return f'<table class="wide">{head}{body}</table>'


def render_html(
    config: dict, source: str, run_id: Optional[str],
    views: list[dict], stats: dict, pv: float,
    open_risk_pct: float, ceiling_pct: float,
    loss_limit: Optional[dict],
) -> str:
    title_run = f' · run {run_id[:8]}' if (source == "sim" and run_id) else ""
    stat_period = "this year" if source == "live" else "this run"

    risk_card = "".join([
        _row("Portfolio value", _money(pv)),
        _row("Open positions", _esc(len(views))),
        _row("Open risk", f'{open_risk_pct:.2f}%'),
        _row("Open-risk ceiling", f'{ceiling_pct:.1f}%'),
        _row("Headroom", f'{ceiling_pct - open_risk_pct:.2f}%'),
    ])

    stats_card = "".join([
        _row(f"Closed trades ({stat_period})", _esc(stats["count"])),
        _row("Win rate", "—" if stats["win_rate"] is None else f'{stats["win_rate"]:.1f}%'),
        _row("Avg R (net)", "—" if stats["avg_r"] is None else f'1:{stats["avg_r"]:.2f}'),
        _row("Gross P&L", f'<span class="{_pnl_class(stats["gross"])}">{_money(stats["gross"])}</span>'),
        _row("Net P&L", f'<span class="{_pnl_class(stats["net"])}">{_money(stats["net"])}</span>'),
    ])

    if loss_limit is not None:
        ll_card = (
            '<div class="card"><h2>Daily Loss Limit</h2><table>'
            + _row("Status", "PAUSED" if loss_limit["paused"] else "OK")
            + _row("Today realised P&L", f'<span class="{_pnl_class(loss_limit["today_pnl"])}">{_money(loss_limit["today_pnl"])}</span>')
            + _row("Limit", f'{loss_limit["limit_pct"]:.1f}%')
            + "</table></div>"
        )
    else:
        ll_card = ""

    extra_css = ".wide th{width:auto;text-align:right} .wide th:first-child,.wide td:first-child{text-align:left}"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Portfolio summary{title_run}</title>
<style>{_CSS}{extra_css}</style></head>
<body>
  <h1>Portfolio Summary <span class="badge">{source.upper()}</span></h1>
  <div class="sub">Generated {date.today().isoformat()}{title_run}</div>
  <div class="grid">
    <div class="card"><h2>Running Risk</h2><table>{risk_card}</table></div>
    <div class="card"><h2>Closed Trades</h2><table>{stats_card}</table></div>
    {ll_card}
  </div>
  <div class="card" style="margin-top:20px"><h2>Open Positions</h2>{_open_table(views)}</div>
</body></html>"""


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_summary_report(
    config: dict, source: str, run_id: Optional[str] = None
) -> str:
    """Generate the portfolio summary HTML; return the written file path."""
    run_id = loader.resolve_run_id(config, source, run_id)

    open_trades = loader.get_open_trades(config, source, run_id)
    views = [_open_view(t, config) for t in open_trades]

    # Closed-trade stats: current calendar year for live, whole run for sim.
    year = date.today().year if source == "live" else None
    closed = loader.get_closed_trades(config, source, run_id, year=year)
    stats = _closed_stats(closed)

    pv = _portfolio_value(config, source, run_id)
    open_risk = sum(v["current_risk"] for v in views)
    open_risk_pct = (open_risk / pv * 100.0) if pv else 0.0
    ceiling_pct = float(config["risk"]["max_open_risk_pct"])

    loss_limit = None
    if source == "live":
        live_db = config["risk"]["db_path"]
        loss_limit = {
            "paused": rl_state.is_trading_paused(live_db),
            "today_pnl": rl_state.get_daily_realized_pnl(live_db),
            "limit_pct": float(config["risk"]["daily_loss_limit_pct"]),
        }

    doc = render_html(config, source, run_id, views, stats, pv,
                      open_risk_pct, ceiling_pct, loss_limit)

    report_dir = Path(config["reporting"]["report_dir"])
    report_dir.mkdir(parents=True, exist_ok=True)
    suffix = f"_{run_id[:8]}" if (source == "sim" and run_id) else ""
    out_path = report_dir / f"portfolio_summary_{source}{suffix}.html"
    out_path.write_text(doc, encoding="utf-8")
    return str(out_path)

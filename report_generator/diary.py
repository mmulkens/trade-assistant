# ---------------------------------------------------------------------------
# diary.py — Per-trade HTML report (RG-01/RG-02/RG-03)
#
# Assembles one self-contained HTML page per closed (or open) trade:
#   - annotated Plotly chart (charts.build_figure)
#   - signal metadata (strategy, conviction, liquidity, run_type)
#   - trade timeline (entry → trail trigger → exit, hold in trading days)
#   - financial summary (prices, shares, gross/net P&L, actual costs)
#   - R multiple achieved vs planned
#   - exit narrative (reason, bot_initiated, gap_filled, optional note)
#
# Inspired by Elder's trade-journal methodology: the page is meant to be read,
# printed, and archived for performance review.  Plotly.js is pulled from a CDN
# so the file stays small; open it in any browser.
# ---------------------------------------------------------------------------

from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

from . import charts
from . import loader
from . import replay
from .loader import Trade


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _money(v: Optional[float]) -> str:
    return "—" if v is None else f"€{v:,.2f}"


def _num(v: Optional[float], dp: int = 2) -> str:
    return "—" if v is None else f"{v:,.{dp}f}"


def _esc(v) -> str:
    return html.escape(str(v)) if v is not None else "—"


def _row(label: str, value: str) -> str:
    return f'<tr><th>{label}</th><td>{value}</td></tr>'


# ---------------------------------------------------------------------------
# Derived metrics
# ---------------------------------------------------------------------------

def _compute_metrics(trade: Trade, rep: replay.ReplayResult, config: dict) -> dict:
    """Compute the financial figures the report displays."""
    entry = trade.entry_price
    rps = trade.risk_per_share
    planned_r = float(config["signal_engine"]["min_rr_ratio"])

    gross = trade.gross_pnl
    net = trade.net_pnl
    if gross is None and trade.exit_price is not None:
        gross = round((trade.exit_price - entry) * trade.shares, 2)

    entry_cost = trade.entry_commission
    exit_cost = trade.exit_commission
    total_costs = None
    if entry_cost is not None or exit_cost is not None:
        total_costs = (entry_cost or 0.0) + (exit_cost or 0.0)
    if net is None and gross is not None and total_costs is not None:
        net = round(gross - total_costs, 2)

    # R multiples: net R is the honest realised figure (net_pnl / initial risk);
    # gross price-R mirrors the design's "achieved 1:3.4" example.
    achieved_r_net = (net / trade.risk_amount) if (net is not None and trade.risk_amount) else None
    achieved_r_gross = ((trade.exit_price - entry) / rps) if (trade.exit_price is not None and rps) else None

    return {
        "gross": gross,
        "net": net,
        "entry_cost": entry_cost,
        "exit_cost": exit_cost,
        "total_costs": total_costs,
        "planned_r": planned_r,
        "achieved_r_net": achieved_r_net,
        "achieved_r_gross": achieved_r_gross,
    }


# ---------------------------------------------------------------------------
# HTML assembly
# ---------------------------------------------------------------------------

_CSS = """
body { font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
       margin: 0; padding: 24px; color: #1a1a1a; background: #fafafa; }
h1 { font-size: 22px; margin: 0 0 4px; }
.sub { color: #666; margin-bottom: 20px; font-size: 14px; }
.grid { display: flex; flex-wrap: wrap; gap: 20px; }
.card { background: #fff; border: 1px solid #e0e0e0; border-radius: 8px;
        padding: 16px 20px; flex: 1 1 280px; }
.card h2 { font-size: 14px; text-transform: uppercase; letter-spacing: .5px;
           color: #888; margin: 0 0 12px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th { text-align: left; color: #555; font-weight: 600; padding: 4px 8px 4px 0;
     white-space: nowrap; vertical-align: top; width: 45%; }
td { text-align: right; padding: 4px 0; font-variant-numeric: tabular-nums; }
.pos { color: #2e7d32; font-weight: 600; }
.neg { color: #c62828; font-weight: 600; }
.chart { background: #fff; border: 1px solid #e0e0e0; border-radius: 8px;
         padding: 8px; margin-bottom: 20px; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 10px;
         font-size: 12px; background: #eee; color: #444; margin-left: 6px; }
"""


def _pnl_class(v: Optional[float]) -> str:
    if v is None:
        return ""
    return "pos" if v >= 0 else "neg"


def render_html(trade: Trade, rep: replay.ReplayResult, config: dict) -> str:
    """Render the full HTML document for one trade."""
    m = _compute_metrics(trade, rep, config)
    fig = charts.build_figure(trade, rep, config)
    chart_html = fig.to_html(full_html=False, include_plotlyjs="cdn")

    source_badge = f'<span class="badge">{trade.source.upper()}</span>'
    if trade.source == "sim" and trade.run_id:
        source_badge += f'<span class="badge">run {trade.run_id[:8]}</span>'

    # --- Signal metadata card ---
    meta = "".join([
        _row("Strategy", _esc(trade.signal_type)),
        _row("Conviction", _esc(trade.conviction)),
        _row("Liquidity", _esc(trade.liquidity_class)),
        _row("Run type", _esc(trade.run_type)),
        _row("ISIN", _esc(trade.isin)),
    ])

    # --- Timeline card ---
    trigger = (rep.trail_trigger_date.date().isoformat()
               if rep.trail_triggered and rep.trail_trigger_date is not None else "not triggered")
    timeline = "".join([
        _row("Entry date", _esc(trade.entry_date)),
        _row("Trail trigger", _esc(trigger)),
        _row("Exit date", _esc(trade.exit_date or "open")),
        _row("Hold (trading days)", _esc(rep.hold_trading_days)),
        _row("Peak high", _money(rep.peak_high)),
    ])

    # --- Financial summary card ---
    fin = "".join([
        _row("Entry price", _money(trade.entry_price)),
        _row("Exit price", _money(trade.exit_price)),
        _row("Shares", _esc(trade.shares)),
        _row("Initial stop", _money(rep.initial_stop)),
        _row("Final stop", _money(rep.final_stop)),
        _row("Gross P&L", f'<span class="{_pnl_class(m["gross"])}">{_money(m["gross"])}</span>'),
        _row("Costs (entry+exit)", _money(m["total_costs"])),
        _row("Net P&L", f'<span class="{_pnl_class(m["net"])}">{_money(m["net"])}</span>'),
    ])

    # --- R multiple card ---
    r_card = "".join([
        _row("Planned R", f'1:{m["planned_r"]:.1f}'),
        _row("Achieved R (net)", "—" if m["achieved_r_net"] is None else f'1:{m["achieved_r_net"]:.2f}'),
        _row("Achieved R (gross)", "—" if m["achieved_r_gross"] is None else f'1:{m["achieved_r_gross"]:.2f}'),
        _row("Risk amount", _money(trade.risk_amount)),
    ])

    # --- Exit narrative card ---
    bot = ("bot" if trade.bot_initiated else "manual") if trade.bot_initiated is not None else "—"
    narrative = "".join([
        _row("Exit reason", _esc(trade.exit_reason or "—")),
        _row("Initiated by", bot),
        _row("Gap filled", "yes" if trade.gap_filled else "no"),
        _row("Note", _esc(trade.exit_note)),
    ])

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Trade diary — {_esc(trade.ticker)} {_esc(trade.entry_date)}</title>
<style>{_CSS}</style></head>
<body>
  <h1>{_esc(trade.ticker)} — Trade Diary {source_badge}</h1>
  <div class="sub">Entered {_esc(trade.entry_date)} · Exited {_esc(trade.exit_date or 'open')}</div>
  <div class="chart">{chart_html}</div>
  <div class="grid">
    <div class="card"><h2>Signal</h2><table>{meta}</table></div>
    <div class="card"><h2>Timeline</h2><table>{timeline}</table></div>
    <div class="card"><h2>Financials</h2><table>{fin}</table></div>
    <div class="card"><h2>R Multiple</h2><table>{r_card}</table></div>
    <div class="card"><h2>Exit Narrative</h2><table>{narrative}</table></div>
  </div>
</body></html>"""


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_trade_report(
    config: dict,
    source: str,
    ticker: str,
    entry_date: str,
    run_id: Optional[str] = None,
) -> str:
    """Generate a per-trade HTML diary; return the written file path."""
    trade = loader.get_trade(config, source, ticker, entry_date, run_id)
    rep = replay.replay_trade(trade, config)
    doc = render_html(trade, rep, config)

    report_dir = Path(config["reporting"]["report_dir"])
    report_dir.mkdir(parents=True, exist_ok=True)
    out_path = report_dir / f"trade_{ticker}_{entry_date}.html"
    out_path.write_text(doc, encoding="utf-8")
    return str(out_path)

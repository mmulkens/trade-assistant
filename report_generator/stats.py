# ---------------------------------------------------------------------------
# stats.py — Reusable aggregate statistics over a list of Trades
#
# Shared by portfolio.py (summary) and book.py (overview) so the win-rate / R /
# cost figures are computed in exactly one place.  Pure functions over Trade
# lists; no IO.
# ---------------------------------------------------------------------------

from __future__ import annotations

from typing import Optional

from .loader import Trade


def closed_stats(trades: list[Trade]) -> dict:
    """Win rate, average R, profit factor, and P&L over closed trades."""
    n = len(trades)
    wins = [t for t in trades if (t.net_pnl or 0) >= 0]
    losses = [t for t in trades if (t.net_pnl or 0) < 0]
    gross = sum((t.gross_pnl or 0.0) for t in trades)
    net = sum((t.net_pnl or 0.0) for t in trades)
    win_sum = sum((t.net_pnl or 0.0) for t in wins)
    loss_sum = sum((t.net_pnl or 0.0) for t in losses)
    rs = [t.net_pnl / t.risk_amount for t in trades if t.net_pnl is not None and t.risk_amount]
    return {
        "count": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": (len(wins) / n * 100.0) if n else None,
        "gross": gross,
        "net": net,
        "avg_r": (sum(rs) / len(rs)) if rs else None,
        "avg_win": (win_sum / len(wins)) if wins else None,
        "avg_loss": (loss_sum / len(losses)) if losses else None,
        "profit_factor": (win_sum / abs(loss_sum)) if loss_sum else None,
    }


def cost_analysis(trades: list[Trade]) -> dict:
    """Transaction-cost breakdown over closed trades.

    In the simulation the only modelled cost is Belgian TOB (config costs.tob_pct,
    0.35% per side → 0.70% round trip) charged on position NOTIONAL.  IBKR
    commissions and slippage are NOT modelled, so live costs will run higher.
    """
    closed = [t for t in trades if t.is_closed]
    entry_costs = sum((t.entry_commission or 0.0) for t in closed)
    exit_costs = sum((t.exit_commission or 0.0) for t in closed)
    total = entry_costs + exit_costs
    gross = sum((t.gross_pnl or 0.0) for t in closed)
    net = sum((t.net_pnl or 0.0) for t in closed)
    turnover = sum(
        (t.entry_price * t.shares) + ((t.exit_price or 0.0) * t.shares) for t in closed
    )
    n = len(closed)
    return {
        "n": n,
        "entry_costs": entry_costs,
        "exit_costs": exit_costs,
        "total": total,
        "avg_cost": (total / n) if n else 0.0,
        "turnover": turnover,
        "cost_pct_turnover": (total / turnover * 100.0) if turnover else 0.0,
        "gross": gross,
        "net": net,
        "haircut_pct": ((1 - net / gross) * 100.0) if gross else None,
    }

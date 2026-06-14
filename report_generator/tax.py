# ---------------------------------------------------------------------------
# tax.py — Annual tax export CSV (RG-05/RG-06/RG-07)
#
# Belgian capital-gains compliance (applicable from 2027 on annual profits above
# €10,000).  One row per CLOSED position in the chosen calendar year, plus a
# final aggregate row.  Filtered on the EXIT year — the realisation is the
# taxable event.
#
# Per-position fields (RG-05): ISIN, instrument, open date, close date, quantity,
# entry price, exit price, gross P&L, actual costs (entry+exit), net P&L.
# Aggregate row (RG-07): total gross profit, total costs, total net profit.
#
# Live trades carry a real ISIN (IBKR contract details, stored at signal time).
# Simulated trades carry a 'WF-ISIN-…' pseudo-ISIN (see loader._pseudo_isin) so
# the format can be previewed before going live — such a file is clearly marked
# as simulated and is NOT a compliant return.
# ---------------------------------------------------------------------------

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd

from . import loader
from .loader import Trade

# Column order of the export — kept stable for downstream tax software.
_COLUMNS = [
    "isin", "instrument", "open_date", "close_date", "quantity",
    "entry_price", "exit_price", "gross_pnl", "costs", "net_pnl",
]


def _trade_to_row(t: Trade) -> dict:
    """Map a closed Trade to one tax-export row."""
    costs = (t.entry_commission or 0.0) + (t.exit_commission or 0.0)
    gross = t.gross_pnl
    if gross is None and t.exit_price is not None:
        gross = round((t.exit_price - t.entry_price) * t.shares, 2)
    net = t.net_pnl
    if net is None and gross is not None:
        net = round(gross - costs, 2)
    return {
        "isin": t.isin,
        "instrument": t.instrument_name,
        "open_date": t.entry_date,
        "close_date": t.exit_date,
        "quantity": t.shares,
        "entry_price": round(t.entry_price, 4),
        "exit_price": (round(t.exit_price, 4) if t.exit_price is not None else None),
        "gross_pnl": (round(gross, 2) if gross is not None else None),
        "costs": round(costs, 2),
        "net_pnl": (round(net, 2) if net is not None else None),
    }


def build_dataframe(config: dict, source: str, year: int,
                    run_id: Optional[str] = None) -> pd.DataFrame:
    """Build the tax-export DataFrame (positions + aggregate row)."""
    trades = loader.get_closed_trades(config, source, run_id, year=year)
    rows = [_trade_to_row(t) for t in trades]
    df = pd.DataFrame(rows, columns=_COLUMNS)

    # Aggregate row (RG-07): totals across the year.
    total = {c: None for c in _COLUMNS}
    total["isin"] = "TOTAL"
    total["instrument"] = f"ANNUAL AGGREGATE {year}"
    total["gross_pnl"] = round(df["gross_pnl"].fillna(0).sum(), 2)
    total["costs"] = round(df["costs"].fillna(0).sum(), 2)
    total["net_pnl"] = round(df["net_pnl"].fillna(0).sum(), 2)

    return pd.concat([df, pd.DataFrame([total], columns=_COLUMNS)], ignore_index=True)


def generate_tax_export(config: dict, source: str, year: int,
                        run_id: Optional[str] = None) -> str:
    """Write the annual tax-export CSV; return the file path."""
    run_id = loader.resolve_run_id(config, source, run_id)
    df = build_dataframe(config, source, year, run_id)

    report_dir = Path(config["reporting"]["report_dir"])
    report_dir.mkdir(parents=True, exist_ok=True)
    suffix = f"_{run_id[:8]}" if (source == "sim" and run_id) else ""
    out_path = report_dir / f"tax_{year}_{source}{suffix}.csv"
    df.to_csv(out_path, index=False, encoding="utf-8")
    return str(out_path)

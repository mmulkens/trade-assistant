# ---------------------------------------------------------------------------
# output.py — Watchlist rendering: CSV file + console table
#
# The screener emits its ranked watchlist three ways (the design frames it as a
# daily review surface AND a calibration proving ground):
#   - SQLite (screener/db.py)  — queryable history for a future dashboard.
#   - CSV (here)               — one timestamped file per run for daily review
#                                and spreadsheet poking.
#   - console (here)           — a compact table printed on run.
# This module owns the CSV + console; SQLite is db.py's job.
# ---------------------------------------------------------------------------

from __future__ import annotations

import csv
from dataclasses import asdict, fields
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .screener import WatchlistRow


def write_csv(rows: list["WatchlistRow"], csv_dir: str, scan_date: str) -> str:
    """Write the watchlist to <csv_dir>/vcp_watchlist_<scan_date>.csv.

    Columns are the full WatchlistRow field set (every diagnostic, not just the
    headline ones) so the CSV doubles as a calibration export.  An empty
    watchlist still writes a header-only file, so a run always leaves a trace of
    what was screened.  Returns the path written.
    """
    Path(csv_dir).mkdir(parents=True, exist_ok=True)
    path = Path(csv_dir) / f"vcp_watchlist_{scan_date}.csv"

    # Derive the column order from the dataclass; `rank` leads so the file reads
    # top-of-watchlist first.
    from .screener import WatchlistRow as _WR
    cols = [f.name for f in fields(_WR)]
    cols = ["rank"] + [c for c in cols if c != "rank"]

    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))
    return str(path)


def print_table(rows: list["WatchlistRow"]) -> None:
    """Print a compact ranked table of the watchlist to stdout.

    Shows the headline columns a human scans first; the full detail lives in the
    CSV and the database.  Non-actionable (EU) names are flagged so screening
    never blurs into actionability.
    """
    if not rows:
        print("\nNo VCP setups passed the screen.")
        return

    print(
        f"\n{'#':>3}  {'Ticker':<12} {'Mkt':<7} {'RS':>5} {'ATRr':>6} "
        f"{'BaseLen':>7} {'L.slope':>8} {'L.R2':>6} {'Pivot%':>7} "
        f"{'Tele':>5} {'Tight':>6} {'Flag'}"
    )
    print("-" * 92)
    for r in rows:
        def _n(x, fmt):
            return format(x, fmt) if x is not None else "-"
        flag = "" if r.actionable else "WATCH-ONLY"
        print(
            f"{r.rank:>3}  {r.ticker:<12} {r.home_market:<7} "
            f"{_n(r.rs_rank, '>5.0f')} {_n(r.atr20_atr100, '>6.2f')} "
            f"{_n(r.base_length, '>7d')} {_n(r.left_slope, '>8.4f')} "
            f"{_n(r.left_r2, '>6.2f')} {_n(r.dist_from_pivot_pct, '>7.2f')} "
            f"{('Y' if r.telescope_ok else 'n'):>5} "
            f"{('Y' if r.tightness_ok else 'n'):>6} {flag}"
        )

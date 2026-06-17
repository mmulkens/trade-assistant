# ---------------------------------------------------------------------------
# __main__.py — CLI entry point for the Report Generator
#
# Usage:
#   python -m report_generator trade <TICKER> <ENTRY_DATE> [--source sim|live] [--run-id ID]
#   python -m report_generator summary                      [--source sim|live] [--run-id ID]
#   python -m report_generator tax <YEAR>                   [--source sim|live] [--run-id ID]
#
#   --source   data source; default 'live' (the live bot's risk.db).
#              'sim' reads the walk-forward wf_sim.db.
#   --run-id   sim only; selects a wf_runs run.  Omit to use the latest run.
#
# Examples:
#   python -m report_generator trade ASML 2026-04-12
#   python -m report_generator trade AAPL 2025-03-14 --source sim
#   python -m report_generator summary --source sim
#   python -m report_generator tax 2026 --source sim --run-id 2d575306-...
#
# Thin orchestrator: all logic lives in diary.py / portfolio.py / tax.py.
# Reads SQLite + Parquet cache only — no IBKR, no live bot connection (RG-09).
# ---------------------------------------------------------------------------

import argparse
import sys

from . import book, diary, portfolio, tax
from .loader import SOURCES, load_config


def _add_source_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--source", choices=SOURCES, default="live",
                   help="data source (default: live)")
    p.add_argument("--run-id", default=None,
                   help="sim run_id (default: latest run); ignored for live")


def main() -> None:
    parser = argparse.ArgumentParser(prog="report_generator")
    sub = parser.add_subparsers(dest="command", required=True)

    p_trade = sub.add_parser("trade", help="per-trade HTML diary")
    p_trade.add_argument("ticker")
    p_trade.add_argument("entry_date", help="trade entry date YYYY-MM-DD")
    _add_source_args(p_trade)

    p_summary = sub.add_parser("summary", help="portfolio summary report")
    _add_source_args(p_summary)

    p_tax = sub.add_parser("tax", help="annual tax export CSV")
    p_tax.add_argument("year", type=int)
    _add_source_args(p_tax)

    p_book = sub.add_parser("book", help="full trade book: overview + every diary")
    _add_source_args(p_book)
    p_book.add_argument("--workers", type=int, default=None,
                        help="parallel diary workers (default: min(8, cpu count))")

    args = parser.parse_args()
    config = load_config()

    try:
        if args.command == "trade":
            path = diary.generate_trade_report(
                config, args.source, args.ticker, args.entry_date, args.run_id)
            print(f"Trade diary written: {path}")

        elif args.command == "summary":
            path = portfolio.generate_summary_report(config, args.source, args.run_id)
            print(f"Portfolio summary written: {path}")

        elif args.command == "tax":
            path = tax.generate_tax_export(config, args.source, args.year, args.run_id)
            print(f"Tax export written: {path}")

        elif args.command == "book":
            path = book.generate_book(config, args.source, args.run_id, args.workers)
            print(f"Trade book written: {path}")

    except (ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

"""
CLI entry point for the VCP Screener.

Usage:
    python -m screener                          # screen the full watchlist
    python -m screener AAPL MSFT NVDA           # screen specific tickers
    python -m screener --as-of 2026-06-30       # screen as of a past trading day
    python -m screener --config /path/to.yaml   # custom config file
    python -m screener --no-db                  # skip SQLite persistence (CSV + console only)

What this does:
    1. Loads config.yaml and resolves the ticker list (args or watchlist files).
    2. Initialises ./data/screener.db (creates the watchlist table if absent).
    3. VcpScreener.prepare() — loads full OHLCV once and pre-computes series.
    4. VcpScreener.scan(as_of_date) — runs the full VCP pipeline and ranks.
    5. Persists the ranked watchlist to SQLite + a timestamped CSV, and prints
       a compact table.

Logs are JSON-lines at ./logs/screener_YYYY-MM-DD.jsonl — every surviving name
is logged, and (at DEBUG) every rejected name with its gate values, so gate
thresholds can be calibrated against observed distributions.
"""
import argparse
import sys
from pathlib import Path

import yaml


def _load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _tickers_from_file(path: str) -> list[str]:
    """One ticker per line; blank lines and '#' comments ignored."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def _load_watchlist(config: dict) -> list[str]:
    """Build the ticker list from every '*_file' watchlist source + inline custom.

    Reuses the signal engine's watchlist convention so one ticker universe
    serves both the engine and the screener.  Duplicates are removed preserving
    first-seen order.
    """
    wl = config.get("watchlist", {})
    tickers: list[str] = []
    for key, path in wl.items():
        if key.endswith("_file") and path and Path(path).exists():
            tickers.extend(_tickers_from_file(path))
    tickers.extend(wl.get("custom", []))
    return list(dict.fromkeys(tickers))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Trade Assistant — VCP Screener (watchlist, not orders)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--as-of", default=None, metavar="YYYY-MM-DD",
                        help="Screen as of this last-completed trading day (default: latest cached bar)")
    parser.add_argument("--no-db", action="store_true", help="Skip SQLite persistence (CSV + console only)")
    parser.add_argument("--limit", type=int, default=0, metavar="N",
                        help="Print only the top N rows (0 = all); CSV/DB still get everything")
    parser.add_argument("tickers", nargs="*", metavar="TICKER",
                        help="Tickers to screen (overrides the watchlist if provided)")
    args = parser.parse_args()

    config = _load_config(args.config)
    tickers = args.tickers or _load_watchlist(config)
    if not tickers:
        print("No tickers specified. Pass tickers as arguments or populate the "
              "watchlist.*_file entries in config.yaml.", file=sys.stderr)
        sys.exit(1)

    from utils.json_logger import get_logger
    from screener.screener import VcpScreener
    from screener import db, output

    sc = config.get("screener", {})
    log_dir = config.get("logging", {}).get("log_dir", "./logs")
    logger = get_logger("screener", log_dir)

    db_path = sc.get("db_path", "./data/screener.db")
    csv_dir = sc.get("csv_dir", config.get("reporting", {}).get("report_dir", "./reports"))

    if not args.no_db:
        db.init_db(db_path)

    screener = VcpScreener(config, logger)
    prepared = screener.prepare(tickers)
    rows = screener.scan(prepared, as_of_date=args.as_of)

    # scan_date for the CSV filename: the as-of bar of the first row, else today.
    scan_date = rows[0].scan_date if rows else (args.as_of or "latest")

    saved = 0
    if not args.no_db:
        saved = db.save_rows(rows, db_path)
    csv_path = output.write_csv(rows, csv_dir, scan_date)

    print(f"\nScreened {len(prepared)} eligible names  ->  {len(rows)} VCP setup(s).")
    print(f"CSV:    {csv_path}")
    if not args.no_db:
        print(f"SQLite: {db_path}  ({saved} row(s) appended)")

    output.print_table(rows[: args.limit] if args.limit > 0 else rows)
    sys.exit(0)


if __name__ == "__main__":
    main()

# ---------------------------------------------------------------------------
# db.py — SQLite persistence for the VCP screener watchlist
#
# Follows the signal engine's db.py conventions exactly so the two are familiar
# and a future screener dashboard can read this the same way the Report
# Generator reads signals.db / wf_sim.db:
#   - a single _COLUMNS list is the one source of truth for both CREATE TABLE
#     and forward-only ALTER TABLE migration;
#   - booleans are stored as INTEGER (0/1) — SQLite has no boolean type;
#   - writes go through executemany in one transaction (all-or-nothing).
#
# Every scan appends its rows (keyed by run_timestamp + scan_date), so the table
# is an append-only history: calibration queries ("what did the RS-rank
# distribution of survivors look like last month?") and a dashboard's sort /
# filter both run off this one table.  The file (screener.db) is kept separate
# from signals.db and wf_sim.db so screener history archives independently.
# ---------------------------------------------------------------------------

import sqlite3
from dataclasses import fields as _dc_fields
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .screener import WatchlistRow

# (column_name, sql_type).  Order matches WatchlistRow so the insert can be
# generated from the dataclass without a hand-maintained value tuple.
_COLUMNS: list[tuple[str, str]] = [
    ("id",                          "INTEGER PRIMARY KEY AUTOINCREMENT"),
    ("ticker",                      "TEXT NOT NULL"),
    ("home_market",                 "TEXT"),
    ("actionable",                  "INTEGER"),
    ("scan_date",                   "TEXT NOT NULL"),
    ("run_timestamp",               "TEXT NOT NULL"),
    ("rs_rank",                     "REAL"),
    ("rs_metric",                   "REAL"),
    ("atr20_atr100",                "REAL"),
    ("base_start",                  "TEXT"),
    ("base_length",                 "INTEGER"),
    ("left_slope",                  "REAL"),
    ("left_r2",                     "REAL"),
    ("right_slope",                 "REAL"),
    ("right_r2",                    "REAL"),
    ("breakpoint_jitter",           "INTEGER"),
    ("telescope_ok",                "INTEGER"),
    ("telescope_r1",                "REAL"),
    ("telescope_r2",                "REAL"),
    ("telescope_r3",                "REAL"),
    ("tightness_ok",                "INTEGER"),
    ("max_daily_range_pct",         "REAL"),
    ("per_contraction_dryup",       "REAL"),
    ("dist_from_pivot_pct",         "REAL"),
    ("final_contraction_depth_atr", "REAL"),
    ("base_length_ok",              "INTEGER"),
    ("price",                       "REAL"),
    ("dollar_vol_median_ref",       "REAL"),
    ("rank_score",                  "REAL"),
    ("rank",                        "INTEGER"),
]

# Fields that are booleans on WatchlistRow and must be coerced to 0/1/None.
_BOOL_FIELDS = {"actionable", "telescope_ok", "tightness_ok", "base_length_ok"}

_MIGRATABLE = [c for c in _COLUMNS if "PRIMARY KEY" not in c[1]]
_INSERT_COLS = [name for name, _ in _MIGRATABLE]

_CREATE = (
    "CREATE TABLE IF NOT EXISTS watchlist (\n"
    + ",\n".join(f"    {name:28s} {sql_type}" for name, sql_type in _COLUMNS)
    + "\n)"
)
_INSERT = (
    f"INSERT INTO watchlist ({', '.join(_INSERT_COLS)}) "
    f"VALUES ({', '.join('?' for _ in _INSERT_COLS)})"
)


def init_db(db_path: str) -> None:
    """Create the watchlist table if absent, then add any missing columns.

    Safe to call on every run.  New columns (schema additions) are appended to
    an older on-disk table via ALTER TABLE ADD COLUMN, so screener history is
    preserved across schema versions (forward-only migration).
    """
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(_CREATE)
        existing = {row[1] for row in conn.execute("PRAGMA table_info(watchlist)")}
        for name, sql_type in _MIGRATABLE:
            if name not in existing:
                base_type = sql_type.split()[0]
                conn.execute(f"ALTER TABLE watchlist ADD COLUMN {name} {base_type}")


def save_rows(rows: list["WatchlistRow"], db_path: str) -> int:
    """Append watchlist rows to the database in one transaction.

    Booleans are coerced to 0/1 (None stays NULL).  Returns the number of rows
    inserted (0 for an empty watchlist).
    """
    if not rows:
        return 0

    field_names = [f.name for f in _dc_fields(rows[0])]
    missing = [c for c in _INSERT_COLS if c not in field_names]
    if missing:
        raise ValueError(f"WatchlistRow is missing DB columns: {missing}")

    values = []
    for row in rows:
        rec = []
        for col in _INSERT_COLS:
            v = getattr(row, col)
            if col in _BOOL_FIELDS and v is not None:
                v = int(bool(v))
            rec.append(v)
        values.append(tuple(rec))

    with sqlite3.connect(db_path) as conn:
        conn.executemany(_INSERT, values)
    return len(values)

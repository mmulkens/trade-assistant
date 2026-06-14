# ---------------------------------------------------------------------------
# loader.py — Unified, normalized access to trade records across both sources
#
# The Report Generator must serve two databases whose position schemas diverge:
#
#   live  → risk_positions (risk.db)     columns: opened_at / closed_at /
#           close_price / close_reason / realized_pnl / isin / peak_price /
#           trail_trigger_price / target_price / run_type / liquidity_class …
#
#   sim   → wf_positions (wf_sim.db)      columns: entry_date / exit_date /
#           exit_price / exit_reason / gap_filled / risk_amount … and is
#           MISSING isin, target_price, peak_price, trail_trigger_price,
#           run_type, liquidity_class, bot_initiated, exit_note.
#
# Rather than scatter `if source == 'live'` branches through the chart, diary,
# tax and summary code, every row is normalized here into a single Trade
# dataclass.  Downstream modules only ever see a Trade — they neither know nor
# care which database it came from.
#
# Fields the sim schema does not store are reconstructed or defaulted:
#   - target_price : recomputed entry + min_rr_ratio × risk_per_share
#                    (the same geometry the Signal Engine uses)
#   - peak_price / trail progression : NOT filled here — they are replayed from
#                    cached OHLCV by replay.py using the shared sim driver, so
#                    the chart and the simulation can never disagree.
#   - isin         : a deterministic pseudo-ISIN (see _pseudo_isin) so the tax
#                    export has a stable identifier for simulated trades.
#
# This module performs DB reads only — no writes, no IBKR, no logging side
# effects beyond raising clear errors when a requested trade is absent.
# ---------------------------------------------------------------------------

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

# Valid --source values, surfaced in error messages and the CLI.
SOURCES = ("live", "sim")


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config() -> dict:
    """Load config.yaml from the project root (parent of this package)."""
    root = Path(__file__).parent.parent
    with open(root / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def db_path_for_source(config: dict, source: str) -> str:
    """Map a --source value to the SQLite file that holds its positions.

    live → risk.db_path            (risk_positions, written by the live bot)
    sim  → walk_forward.wf_db_path (wf_positions, written by the simulator)
    """
    if source == "live":
        return config["risk"]["db_path"]
    if source == "sim":
        return config["walk_forward"]["wf_db_path"]
    raise ValueError(f"Unknown source {source!r}; expected one of {SOURCES}")


# ---------------------------------------------------------------------------
# Normalized trade record
# ---------------------------------------------------------------------------

@dataclass
class Trade:
    """One trade, normalized across the live and sim schemas.

    Every downstream consumer (charts, diary, tax, summary) reads only these
    fields.  Optional fields are None when the source does not record them and
    they could not be reconstructed.
    """

    source: str                       # 'live' | 'sim'
    run_id: Optional[str]             # sim only; None for live
    ticker: str
    isin: str                         # real (live) or pseudo (sim)
    instrument_name: str              # = ticker (no separate name source yet)

    # Signal metadata
    signal_type: Optional[str]
    conviction: Optional[str]
    liquidity_class: Optional[str]
    run_type: Optional[str]

    # Entry
    entry_date: str                   # 'YYYY-MM-DD'
    entry_price: float
    fill_price: float
    shares: int
    stop_price: float                 # INITIAL stop at entry
    target_price: Optional[float]
    risk_per_share: float
    risk_amount: float
    entry_commission: Optional[float]

    # Exit (None while still open)
    exit_date: Optional[str]
    exit_price: Optional[float]
    exit_commission: Optional[float]
    exit_reason: Optional[str]
    gap_filled: bool
    bot_initiated: Optional[bool]
    exit_note: Optional[str]

    # Outcome
    gross_pnl: Optional[float]
    net_pnl: Optional[float]

    # Trail / peak (live stores these; sim recomputes via replay.py)
    peak_price: Optional[float]
    trail_triggered: bool
    trail_trigger_price: Optional[float]

    @property
    def is_closed(self) -> bool:
        return self.exit_date is not None


# ---------------------------------------------------------------------------
# Pseudo-ISIN for simulated trades
# ---------------------------------------------------------------------------

def _pseudo_isin(ticker: str) -> str:
    """Deterministic placeholder ISIN for simulated trades (RG-05).

    Real ISINs only exist for live trades (sourced from IBKR contract details).
    Simulated trades have none, but the tax export still needs a stable, unique
    identifier per instrument so the format can be previewed before going live.

    Form: 'WF-ISIN-' + ticker left-padded with zeros to 6 chars, e.g.
        AAPL  → 'WF-ISIN-00AAPL'
        GOOGL → 'WF-ISIN-0GOOGL'
    The 'WF-' prefix makes it obvious in any export that the row is simulated,
    never a real taxable event.
    """
    return f"WF-ISIN-{ticker.upper().zfill(6)}"


# ---------------------------------------------------------------------------
# Row → Trade normalization
# ---------------------------------------------------------------------------

def _iso_date(value: Optional[str]) -> Optional[str]:
    """Reduce an ISO timestamp or date to a plain 'YYYY-MM-DD' string."""
    if not value:
        return None
    return str(value)[:10]


def _trade_from_live_row(row: dict) -> Trade:
    """Normalize a risk_positions row into a Trade.

    Important: risk_positions.stop_price / risk_per_share / risk_amount are all
    advanced in-place by the Position Manager's trail (see
    position_manager.state.update_position_stop), so the stored values reflect
    the FINAL trailed stop, not the entry stop.  The chart needs the INITIAL
    stop.  position_risk_pct and portfolio_value_at_open are NOT trailed, so we
    recover the initial risk from them: initial_risk = pct/100 × pv_at_open.
    """
    entry_price = float(row["entry_price"])
    fill_price = float(row.get("fill_price") or entry_price)
    shares = int(row["shares"])
    stored_stop = float(row["stop_price"])

    pv_at_open = row.get("portfolio_value_at_open")
    pos_risk_pct = row.get("position_risk_pct")
    if pv_at_open and pos_risk_pct and shares:
        risk_amount = float(pos_risk_pct) / 100.0 * float(pv_at_open)
        risk_per_share = risk_amount / shares
    else:
        # Pre-trail or missing snapshot: stored figures still equal the initial.
        risk_per_share = float(row.get("risk_per_share") or (entry_price - stored_stop))
        risk_amount = float(row.get("risk_amount") or risk_per_share * shares)
    stop_price = round(entry_price - risk_per_share, 4)

    # Prefer the PM-maintained gross/net columns; fall back to realized_pnl.
    gross_pnl = row.get("gross_pnl")
    net_pnl = row.get("net_pnl")
    if net_pnl is None:
        net_pnl = row.get("realized_pnl")

    return Trade(
        source="live",
        run_id=None,
        ticker=row["ticker"],
        isin=row.get("isin") or "",
        instrument_name=row["ticker"],
        signal_type=row.get("signal_type"),
        conviction=row.get("conviction"),
        liquidity_class=row.get("liquidity_class"),
        run_type=row.get("run_type"),
        entry_date=_iso_date(row.get("opened_at")),
        entry_price=entry_price,
        fill_price=fill_price,
        shares=shares,
        stop_price=stop_price,
        target_price=row.get("target_price"),
        risk_per_share=risk_per_share,
        risk_amount=risk_amount,
        entry_commission=row.get("entry_commission"),
        exit_date=_iso_date(row.get("closed_at")),
        exit_price=row.get("close_price"),
        exit_commission=row.get("exit_commission"),
        exit_reason=row.get("close_reason"),
        gap_filled=False,  # not tracked on the live schema
        bot_initiated=(bool(row["bot_initiated"]) if row.get("bot_initiated") is not None else None),
        exit_note=row.get("exit_note"),
        gross_pnl=(float(gross_pnl) if gross_pnl is not None else None),
        net_pnl=(float(net_pnl) if net_pnl is not None else None),
        peak_price=row.get("peak_price"),
        trail_triggered=bool(row.get("trail_triggered")),
        trail_trigger_price=row.get("trail_trigger_price"),
    )


def _sim_initial_geometry(
    conn: sqlite3.Connection, run_id: str, ticker: str, entry_date: str,
    entry_fill: float, risk_per_share: float, config: dict,
) -> tuple[float, Optional[float]]:
    """Authoritative initial stop + target for a simulated position.

    wf_positions.stop_price is advanced in place by the trail, so it is NOT the
    initial stop.  The immutable initial geometry lives in wf_signals — the
    'entered' signal that created this position, dated the trading day before
    entry.  We read it directly rather than reconstruct it.

    Why reconstruction was wrong: the sim fills at reference × (1 + entry_buffer),
    so wf_positions.entry_price is the FILL, but stop/risk were computed on the
    REFERENCE price.  `entry_fill − risk_amount/shares` therefore overstates the
    stop by the entry buffer.  The fallback below corrects for that when the
    signal row is somehow missing.
    """
    sig = conn.execute(
        "SELECT stop_price, target_price FROM wf_signals "
        "WHERE run_id = ? AND ticker = ? AND action = 'entered' AND signal_date < ? "
        "ORDER BY signal_date DESC LIMIT 1",
        (run_id, ticker, entry_date),
    ).fetchone()
    if sig is not None:
        target = float(sig["target_price"]) if sig["target_price"] is not None else None
        return float(sig["stop_price"]), target

    # Fallback: undo the entry buffer to recover the reference price, then apply
    # the Signal Engine's geometry.
    buf = float(config["orders"]["entry_buffer_pct"]) / 100.0
    reference = entry_fill / (1.0 + buf)
    init_stop = round(reference - risk_per_share, 4)
    min_rr = float(config["signal_engine"]["min_rr_ratio"])
    target = round(reference + min_rr * risk_per_share, 4) if risk_per_share > 0 else None
    return init_stop, target


def _trade_from_sim_row(row: dict, config: dict, conn: sqlite3.Connection) -> Trade:
    """Normalize a wf_positions row into a Trade, reconstructing missing fields."""
    entry_price = float(row["entry_price"])   # the FILL price (reference × 1+buffer)
    shares = int(row["shares"])
    risk_amount = float(row["risk_amount"])   # immutable; written once at open
    risk_per_share = risk_amount / shares if shares else 0.0

    ticker = row["ticker"]
    entry_date = _iso_date(row["entry_date"])
    # Initial stop + target from the authoritative signal record (not the
    # trailed wf_positions.stop_price, and not a fill-based reconstruction).
    stop_price, target_price = _sim_initial_geometry(
        conn, row["run_id"], ticker, row["entry_date"],
        entry_price, risk_per_share, config,
    )
    return Trade(
        source="sim",
        run_id=row["run_id"],
        ticker=ticker,
        isin=_pseudo_isin(ticker),
        instrument_name=ticker,
        signal_type=row.get("signal_type"),
        conviction=row.get("conviction"),
        liquidity_class=None,
        run_type="sim",
        entry_date=_iso_date(row["entry_date"]),
        entry_price=entry_price,
        fill_price=entry_price,
        shares=shares,
        stop_price=stop_price,
        target_price=target_price,
        risk_per_share=risk_per_share,
        risk_amount=risk_amount,
        entry_commission=row.get("entry_commission"),
        exit_date=_iso_date(row.get("exit_date")),
        exit_price=row.get("exit_price"),
        exit_commission=row.get("exit_commission"),
        exit_reason=row.get("exit_reason"),
        gap_filled=bool(row.get("gap_filled")),
        bot_initiated=True,  # every simulated trade is bot-initiated by definition
        exit_note=None,
        gross_pnl=(float(row["gross_pnl"]) if row.get("gross_pnl") is not None else None),
        net_pnl=(float(row["net_pnl"]) if row.get("net_pnl") is not None else None),
        peak_price=None,                 # recomputed by replay.py
        trail_triggered=False,           # recomputed by replay.py
        trail_trigger_price=None,
    )


# ---------------------------------------------------------------------------
# Run selection (sim only)
# ---------------------------------------------------------------------------

def latest_run_id(db_path: str) -> Optional[str]:
    """Return the most recently started wf_runs run_id, or None if there are none."""
    if not Path(db_path).exists():
        return None
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT run_id FROM wf_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return row[0] if row else None


def resolve_run_id(config: dict, source: str, run_id: Optional[str]) -> Optional[str]:
    """Resolve the effective run_id for a sim source.

    For live, run_id is irrelevant and None is returned.  For sim, an explicit
    run_id is used as-is; if omitted, the latest run is selected so the common
    case (`--source sim` with no id) just works.
    """
    if source == "live":
        return None
    if run_id:
        return run_id
    db_path = db_path_for_source(config, "sim")
    resolved = latest_run_id(db_path)
    if resolved is None:
        raise ValueError(f"No simulation runs found in {db_path}")
    return resolved


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def _connect(db_path: str) -> sqlite3.Connection:
    if not Path(db_path).exists():
        raise FileNotFoundError(f"Database not found: {db_path}")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def get_trade(
    config: dict,
    source: str,
    ticker: str,
    entry_date: str,
    run_id: Optional[str] = None,
) -> Trade:
    """Fetch a single trade by ticker + entry date for the per-trade diary.

    entry_date is matched as a calendar date ('YYYY-MM-DD'), tolerant of the
    live schema storing a full ISO timestamp in opened_at.
    """
    db_path = db_path_for_source(config, source)
    with _connect(db_path) as conn:
        if source == "live":
            row = conn.execute(
                """SELECT * FROM risk_positions
                    WHERE ticker = ? AND DATE(opened_at) = ?
                    ORDER BY opened_at LIMIT 1""",
                (ticker, entry_date),
            ).fetchone()
            if row is None:
                raise ValueError(
                    f"No live trade for {ticker} entered {entry_date} in {db_path}"
                )
            return _trade_from_live_row(dict(row))

        run_id = resolve_run_id(config, source, run_id)
        row = conn.execute(
            """SELECT * FROM wf_positions
                WHERE ticker = ? AND entry_date = ? AND run_id = ?
                ORDER BY entry_date LIMIT 1""",
            (ticker, entry_date, run_id),
        ).fetchone()
        if row is None:
            raise ValueError(
                f"No sim trade for {ticker} entered {entry_date} in run {run_id}"
            )
        return _trade_from_sim_row(dict(row), config, conn)


def get_open_trades(
    config: dict, source: str, run_id: Optional[str] = None
) -> list[Trade]:
    """All currently-open trades (for the portfolio summary)."""
    db_path = db_path_for_source(config, source)
    with _connect(db_path) as conn:
        if source == "live":
            rows = conn.execute(
                "SELECT * FROM risk_positions WHERE status = 'open' ORDER BY opened_at"
            ).fetchall()
            return [_trade_from_live_row(dict(r)) for r in rows]

        run_id = resolve_run_id(config, source, run_id)
        rows = conn.execute(
            """SELECT * FROM wf_positions
                WHERE run_id = ? AND exit_date IS NULL
                ORDER BY entry_date""",
            (run_id,),
        ).fetchall()
        return [_trade_from_sim_row(dict(r), config, conn) for r in rows]


def get_closed_trades(
    config: dict,
    source: str,
    run_id: Optional[str] = None,
    year: Optional[int] = None,
) -> list[Trade]:
    """All closed trades, ordered by exit date; optionally filtered to one year.

    `year` filters on the EXIT (close) calendar year — the taxable event is the
    realisation, so a position opened in December and closed in January belongs
    to the later year.
    """
    db_path = db_path_for_source(config, source)
    with _connect(db_path) as conn:
        if source == "live":
            sql = "SELECT * FROM risk_positions WHERE status = 'closed'"
            params: list = []
            if year is not None:
                sql += " AND CAST(strftime('%Y', closed_at) AS INTEGER) = ?"
                params.append(year)
            sql += " ORDER BY closed_at"
            rows = conn.execute(sql, params).fetchall()
            return [_trade_from_live_row(dict(r)) for r in rows]

        run_id = resolve_run_id(config, source, run_id)
        sql = "SELECT * FROM wf_positions WHERE run_id = ? AND exit_date IS NOT NULL"
        params = [run_id]
        if year is not None:
            sql += " AND CAST(substr(exit_date, 1, 4) AS INTEGER) = ?"
            params.append(year)
        sql += " ORDER BY exit_date"
        rows = conn.execute(sql, params).fetchall()
        return [_trade_from_sim_row(dict(r), config, conn) for r in rows]

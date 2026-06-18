# ---------------------------------------------------------------------------
# book.py — Full trade book for a run: overview page + every per-trade diary
#
# `python -m report_generator book --source sim [--run-id ID]`
#
# Produces a self-contained folder reports/<run>/ containing:
#   index.html          the overview: equity/drawdown/benchmark figure, R-multiple
#                       distribution, monthly P&L, stat + cost cards, open
#                       positions, and a trade-history table linking to each diary
#   trade_<TICKER>_<entry>.html   one diary per trade (generated in parallel)
#
# The diaries are rendered with a process pool — each is an independent Plotly
# render, so they parallelise cleanly across cores.
# ---------------------------------------------------------------------------

from __future__ import annotations

import copy
import os
import sqlite3
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from walk_forward import storage as wf_storage

from . import diary, equity, loader
from .stats import closed_stats, cost_analysis
from .diary import _CSS, _money, _num, _esc, _row, _pnl_class
from .loader import Trade


# ---------------------------------------------------------------------------
# Parallel diary worker (module-level so it is picklable for ProcessPoolExecutor)
# ---------------------------------------------------------------------------

def _render_diary_worker(args: tuple) -> tuple:
    """Render one diary in a child process. Returns (ticker, entry_date, ok, msg)."""
    config, source, run_id, ticker, entry_date = args
    try:
        path = diary.generate_trade_report(config, source, ticker, entry_date, run_id)
        return (ticker, entry_date, True, path)
    except Exception as exc:  # keep the book building even if one diary fails
        return (ticker, entry_date, False, f"{type(exc).__name__}: {exc}")


def _diary_filename(ticker: str, entry_date: str) -> str:
    return f"trade_{ticker}_{entry_date}.html"


# ---------------------------------------------------------------------------
# History table
# ---------------------------------------------------------------------------

def _hold_days(t: Trade) -> Optional[int]:
    if not t.exit_date:
        return None
    try:
        return (datetime.fromisoformat(t.exit_date) - datetime.fromisoformat(t.entry_date)).days
    except ValueError:
        return None


def _history_table(closed: list[Trade]) -> str:
    """Sortable trade-history table; chronological seq id, ticker links to diary.

    Numeric cells carry a `data-sort` attribute with the raw value so the
    client-side sort orders them numerically (not by the formatted €/R text).
    """
    if not closed:
        return "<p>No closed trades.</p>"

    # (label, left-aligned?) — left for text/date columns, right for numbers.
    cols = [("#", False), ("Ticker", True), ("Strategy", True), ("Conv", True),
            ("Entry", True), ("Exit", True), ("Days", False), ("Shares", False),
            ("Gross €", False), ("Costs €", False), ("Net €", False), ("R", False),
            ("Exit reason", True)]
    head = "<tr>" + "".join(
        f'<th class="{"l" if left else ""}">{_esc(name)}</th>' for name, left in cols
    ) + "</tr>"

    rows = sorted(closed, key=lambda t: (t.entry_date, t.ticker))
    body = ""
    for seq, t in enumerate(rows, start=1):
        r = (t.net_pnl / t.risk_amount) if (t.net_pnl is not None and t.risk_amount) else None
        costs = (t.entry_commission or 0.0) + (t.exit_commission or 0.0)
        days = _hold_days(t)
        href = _diary_filename(t.ticker, t.entry_date)
        body += (
            "<tr>"
            f'<td data-sort="{seq}">{seq}</td>'
            f'<td class="l"><a href="{href}">{_esc(t.ticker)}</a></td>'
            f'<td class="l">{_esc(t.signal_type)}</td>'
            f'<td class="l">{_esc(t.conviction)}</td>'
            f'<td class="l">{_esc(t.entry_date)}</td>'
            f'<td class="l">{_esc(t.exit_date)}</td>'
            f'<td data-sort="{days if days is not None else -1}">{_esc(days)}</td>'
            f'<td data-sort="{t.shares}">{t.shares:,}</td>'
            f'<td data-sort="{t.gross_pnl or 0}" class="{_pnl_class(t.gross_pnl)}">{_money(t.gross_pnl)}</td>'
            f'<td data-sort="{costs}">{_money(costs)}</td>'
            f'<td data-sort="{t.net_pnl or 0}" class="{_pnl_class(t.net_pnl)}">{_money(t.net_pnl)}</td>'
            f'<td data-sort="{r if r is not None else 0}" class="{_pnl_class(r)}">'
            f'{"—" if r is None else f"{r:+.2f}R"}</td>'
            f'<td class="l">{_esc(t.exit_reason)}</td>'
            "</tr>"
        )
    return f'<table class="wide"><thead>{head}</thead><tbody>{body}</tbody></table>'


# Client-side column sort (numeric via data-sort, else text). No dependencies.
_SORT_JS = """
<script>
function rgSort(table, col, th){
  const tb = table.tBodies[0];
  const rows = Array.from(tb.rows);
  const asc = th.dataset.asc !== 'true'; th.dataset.asc = asc;
  rows.sort((a,b)=>{
    let x=a.cells[col].dataset.sort, y=b.cells[col].dataset.sort;
    if(x===undefined) x=a.cells[col].innerText;
    if(y===undefined) y=b.cells[col].innerText;
    const nx=parseFloat(x), ny=parseFloat(y);
    if(!isNaN(nx)&&!isNaN(ny)){x=nx;y=ny;}
    return (x>y?1:x<y?-1:0)*(asc?1:-1);
  });
  rows.forEach(r=>tb.appendChild(r));
}
document.querySelectorAll('table.wide').forEach(t=>{
  Array.from(t.tHead.rows[0].cells).forEach((th,i)=>
    th.addEventListener('click',()=>rgSort(t,i,th)));
});
</script>
"""


# ---------------------------------------------------------------------------
# Overview page
# ---------------------------------------------------------------------------

def _render_overview(
    config: dict, run_id: str, closed: list[Trade], open_trades: list[Trade],
    equity_curve: list[dict], pstart: float,
) -> str:
    s = closed_stats(closed)
    c = cost_analysis(closed)

    overview_fig = equity.build_overview_figure(config, equity_curve, closed, pstart)
    timeline_fig = equity.build_timeline(closed, config)
    r_fig = equity.build_r_histogram(closed)
    m_fig = equity.build_monthly_pnl(closed)
    # Plotly.js once (first figure via CDN), the rest reference it.
    overview_html = overview_fig.to_html(full_html=False, include_plotlyjs="cdn")
    timeline_html = timeline_fig.to_html(full_html=False, include_plotlyjs=False)
    r_html = r_fig.to_html(full_html=False, include_plotlyjs=False)
    m_html = m_fig.to_html(full_html=False, include_plotlyjs=False)

    pend = pstart + s["net"]
    ret_pct = (pend - pstart) / pstart * 100 if pstart else 0.0

    perf_card = "".join([
        _row("Return", f'<span class="{_pnl_class(ret_pct)}">{ret_pct:+.2f}%</span>'),
        _row("Net P&L", f'<span class="{_pnl_class(s["net"])}">{_money(s["net"])}</span>'),
        _row("Closed trades", _esc(s["count"])),
        _row("Win rate", "—" if s["win_rate"] is None else f'{s["win_rate"]:.1f}%'),
        _row("Avg R (net)", "—" if s["avg_r"] is None else f'{s["avg_r"]:+.2f}R'),
        _row("Profit factor", "—" if s["profit_factor"] is None else f'{s["profit_factor"]:.2f}'),
        _row("Avg win", _money(s["avg_win"])),
        _row("Avg loss", _money(s["avg_loss"])),
    ])

    cost_card = "".join([
        _row("Gross P&L", f'<span class="{_pnl_class(c["gross"])}">{_money(c["gross"])}</span>'),
        _row("Total costs", f'<span class="neg">{_money(c["total"])}</span>'),
        _row("Net P&L", f'<span class="{_pnl_class(c["net"])}">{_money(c["net"])}</span>'),
        _row("Avg cost / trade", _money(c["avg_cost"])),
        _row("Turnover", _money(c["turnover"])),
        _row("Cost % of turnover", f'{c["cost_pct_turnover"]:.3f}%'),
        _row("Costs as % of gross", "—" if c["haircut_pct"] is None else f'{c["haircut_pct"]:.1f}%'),
    ])

    open_card = ""
    if open_trades:
        rows = "".join(
            _row(t.ticker, f'entry {t.entry_date} @ {_num(t.entry_price)}')
            for t in open_trades
        )
        open_card = f'<div class="card"><h2>Open at end ({len(open_trades)})</h2><table>{rows}</table></div>'

    # Dedicated history-table styling (the diary _CSS is tuned for 2-col cards).
    extra_css = (
        ".wide{border-collapse:collapse;width:100%;font-size:13px}"
        ".wide thead th{position:sticky;top:0;background:#fff;border-bottom:2px solid #ddd;"
        "padding:7px 10px;text-align:right;white-space:nowrap;color:#555;cursor:pointer;user-select:none}"
        ".wide thead th:hover{color:#1976d2}"
        ".wide tbody td{padding:5px 10px;border-bottom:1px solid #f0f0f0;text-align:right;white-space:nowrap}"
        ".wide tbody tr:nth-child(even){background:#f7f7f7}"
        ".wide tbody tr:hover{background:#eef4fb}"
        ".wide .l{text-align:left}"
        "a{color:#1976d2;text-decoration:none} a:hover{text-decoration:underline}"
    )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Trade book — run {run_id[:8]}</title>
<style>{_CSS}{extra_css}</style></head>
<body>
  <h1>Trade Book <span class="badge">SIM</span><span class="badge">run {run_id[:8]}</span></h1>
  <div class="sub">Generated {date.today().isoformat()} · {s['count']} closed trades</div>

  <div class="chart">{overview_html}</div>
  <div class="chart" style="margin-top:20px">{timeline_html}</div>

  <div class="grid">
    <div class="card"><h2>Performance</h2><table>{perf_card}</table></div>
    <div class="card"><h2>Cost Analysis</h2><table>{cost_card}</table></div>
    {open_card}
  </div>

  <div class="chart" style="margin-top:20px">{r_html}</div>
  <div class="chart">{m_html}</div>

  <div class="card" style="margin-top:20px"><h2>Trade History</h2>{_history_table(closed)}</div>
  {_SORT_JS}
</body></html>"""


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_book(config: dict, source: str, run_id: Optional[str] = None,
                  workers: Optional[int] = None) -> str:
    """Generate the full trade book for a run. Returns the index.html path."""
    if source != "sim":
        # Live has no equity curve table; the book is sim-oriented for now.
        raise ValueError("book is currently supported for --source sim only")

    run_id = loader.resolve_run_id(config, source, run_id)
    closed = loader.get_closed_trades(config, source, run_id)
    open_trades = loader.get_open_trades(config, source, run_id)

    wf_db = loader.db_path_for_source(config, "sim")
    equity_curve = wf_storage.get_equity_curve(wf_db, run_id)
    with sqlite3.connect(wf_db) as conn:
        row = conn.execute(
            "SELECT portfolio_start FROM wf_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
    pstart = float(row[0]) if row else 100000.0

    # Per-run output folder; point the diary writer at it.
    book_dir = Path(config["reporting"]["report_dir"]) / run_id[:8]
    book_dir.mkdir(parents=True, exist_ok=True)
    diary_config = copy.deepcopy(config)
    diary_config["reporting"]["report_dir"] = str(book_dir)

    # Render every trade's diary in parallel.
    all_trades = closed + open_trades
    tasks = [(diary_config, source, run_id, t.ticker, t.entry_date) for t in all_trades]
    n_workers = workers or min(8, (os.cpu_count() or 4))
    ok = 0
    failures = []
    with ProcessPoolExecutor(max_workers=n_workers) as pool:
        futures = [pool.submit(_render_diary_worker, t) for t in tasks]
        for fut in as_completed(futures):
            ticker, entry_date, success, msg = fut.result()
            if success:
                ok += 1
            else:
                failures.append((ticker, entry_date, msg))

    # Overview index.
    doc = _render_overview(config, run_id, closed, open_trades, equity_curve, pstart)
    index_path = book_dir / "index.html"
    index_path.write_text(doc, encoding="utf-8")

    print(f"  diaries: {ok}/{len(tasks)} rendered" + (f", {len(failures)} failed" if failures else ""))
    for tk, ed, msg in failures[:10]:
        print(f"    [fail] {tk} {ed}: {msg}")
    return str(index_path)

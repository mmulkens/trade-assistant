# ---------------------------------------------------------------------------
# wf_progress.py — live progress of a running Walk-Forward simulation.
#
# The runner writes one wf_equity_curve row per simulated day, so the latest
# row for the in-progress run = the current day-loop iteration.  Reads the DB
# read-only (mode=ro) so it never blocks the writer.
#
# Usage:
#   python wf_progress.py                 # latest-started run
#   python wf_progress.py <run_id_prefix> # a specific run
#   # poll every 30s (PowerShell):  while ($true) { python wf_progress.py; sleep 30 }
# ---------------------------------------------------------------------------
import sqlite3, sys
from datetime import datetime, timezone
import pandas as pd

conn = sqlite3.connect('file:./data/wf_sim.db?mode=ro', uri=True, timeout=3)
if len(sys.argv) > 1:
    row = conn.execute("SELECT run_id,sim_start,sim_end,started_at FROM wf_runs "
                       "WHERE run_id LIKE ? ORDER BY started_at DESC LIMIT 1",
                       (sys.argv[1] + '%',)).fetchone()
else:
    row = conn.execute("SELECT run_id,sim_start,sim_end,started_at FROM wf_runs "
                       "ORDER BY started_at DESC LIMIT 1").fetchone()
run_id, sim_start, sim_end, started = row

last_date, n_days, last_value = conn.execute(
    "SELECT MAX(date), COUNT(*), "
    "(SELECT portfolio_value FROM wf_equity_curve WHERE run_id=? ORDER BY date DESC LIMIT 1) "
    "FROM wf_equity_curve WHERE run_id=?", (run_id, run_id)).fetchone()
conn.close()

b = pd.read_parquet('cache/_GSPC.parquet')
idx = b.index.tz_localize(None) if b.index.tz is not None else b.index
total = int(((idx >= pd.Timestamp(sim_start)) & (idx <= pd.Timestamp(sim_end))).sum())

ts = datetime.now().strftime('%H:%M:%S')
if not last_date:
    print(f"[{ts}] {run_id[:8]} {sim_start}->{sim_end}: preparing indicators (no day rows yet)")
else:
    pct = n_days / total * 100 if total else 0
    # ETA from elapsed wall time
    try:
        st = datetime.fromisoformat(started)
        if st.tzinfo is None: st = st.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - st).total_seconds()
        eta = (elapsed / pct * (100 - pct)) / 60 if pct > 0 else 0
        etastr = f"  eta ~{eta:.0f} min"
    except Exception:
        etastr = ""
    print(f"[{ts}] {run_id[:8]} day {last_date}  {n_days}/{total} ({pct:.1f}%)  ${last_value:,.0f}{etastr}")

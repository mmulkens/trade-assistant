import sqlite3, pandas as pd

run = '35b444fc-0357-433f-bc9d-3c443ad689ed'
old = 'c6a6b983'
con = sqlite3.connect('./data/wf_sim.db')

# Exit reasons new run
pos = pd.read_sql(
    "SELECT exit_reason, COUNT(*) as n FROM wf_positions "
    "WHERE run_id=? AND exit_date IS NOT NULL GROUP BY exit_reason ORDER BY n DESC",
    con, params=(run,))
print("=== New run exit reasons ===")
print(pos.to_string(index=False))

# Old run 2022+ slice
old_pos = pd.read_sql(
    "SELECT net_pnl, gross_pnl, risk_amount FROM wf_positions "
    "WHERE run_id LIKE ? AND exit_date >= '2022-01-01' AND exit_date IS NOT NULL",
    con, params=(old + '%',))
print()
print("=== Old run A: 2022-2026 slice ===")
if len(old_pos) > 0:
    old_pos['r']  = pd.to_numeric(old_pos['net_pnl'],   errors='coerce') / pd.to_numeric(old_pos['risk_amount'], errors='coerce')
    old_pos['gr'] = pd.to_numeric(old_pos['gross_pnl'], errors='coerce') / pd.to_numeric(old_pos['risk_amount'], errors='coerce')
    costs = old_pos['gross_pnl'].sum() - old_pos['net_pnl'].sum()
    print(f"Trades: {len(old_pos)}  Net R/t: {old_pos['r'].mean():.3f}  Gross R/t: {old_pos['gr'].mean():.3f}  Costs: ${costs:,.0f}")
else:
    print("Old run not in DB")

con.close()

import sqlite3, pandas as pd, sys

run = 'ec171bdd-7a69-45f7-842b-96a50da4f2e1'
con = sqlite3.connect('./data/wf_sim.db')

r = con.execute('SELECT sim_start,sim_end FROM wf_runs WHERE run_id=?', (run,)).fetchone()
print(f"Period: {r[0]} -> {r[1]}")

eq = pd.read_sql('SELECT date,portfolio_value FROM wf_equity_curve WHERE run_id=? ORDER BY date',
                 con, params=(run,))
start_val = eq['portfolio_value'].iloc[0]
end_val   = eq['portfolio_value'].iloc[-1]
peak      = eq['portfolio_value'].max()
trough    = eq.loc[eq['portfolio_value'].idxmax():, 'portfolio_value'].min()
max_dd    = (trough - peak) / peak * 100
ret       = (end_val - start_val) / start_val * 100
print(f"Return: {ret:.2f}%   MaxDD: {max_dd:.2f}%   Start: ${start_val:,.0f}  End: ${end_val:,.0f}")

pos = pd.read_sql("SELECT * FROM wf_positions WHERE run_id=? AND exit_date IS NOT NULL",
                  con, params=(run,))
print(f"Trades: {len(pos)}")

for col in ('net_pnl', 'gross_pnl', 'risk_amount'):
    pos[col] = pd.to_numeric(pos[col], errors='coerce')

pos['r_mult']  = pos['net_pnl']  / pos['risk_amount']
pos['gross_r'] = pos['gross_pnl'] / pos['risk_amount']

winners = pos[pos['r_mult'] > 0]
losers  = pos[pos['r_mult'] <= 0]
print(f"Winners: {len(winners)} ({len(winners)/len(pos)*100:.1f}%)  "
      f"Losers: {len(losers)} ({len(losers)/len(pos)*100:.1f}%)")
print(f"Avg win R:  {winners['r_mult'].mean():.3f}")
print(f"Avg loss R: {losers['r_mult'].mean():.3f}")
print(f"Avg R/trade (net):   {pos['r_mult'].mean():.3f}")
print(f"Avg R/trade (gross): {pos['gross_r'].mean():.3f}")

gw = winners['gross_pnl'].sum()
gl = abs(losers['gross_pnl'].sum())
if gl > 0:
    print(f"Profit factor (gross): {gw/gl:.3f}")

total_costs = pos['gross_pnl'].sum() - pos['net_pnl'].sum()
print(f"Total gross PnL: ${pos['gross_pnl'].sum():,.0f}")
print(f"Total costs:    -${total_costs:,.0f}")
print(f"Total net PnL:   ${pos['net_pnl'].sum():,.0f}")

con.close()

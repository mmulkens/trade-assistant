"""
Forward-price analysis for trades that exited in the +1R to +2R band.

For each such trade, loads the ticker's cached parquet and computes what
the price did over the 50 bars AFTER the exit date.  Results are expressed
in the original trade's R units so they're directly comparable.

Usage: python _forward_return.py [run_id_prefix]
"""
import sqlite3, pandas as pd, numpy as np, os, sys

RUN    = sys.argv[1] if len(sys.argv) > 1 else '35b444fc'
BARS   = 50
R_LOW  = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
R_HIGH = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
CACHE  = './cache'

con = sqlite3.connect('./data/wf_sim.db')
pos = pd.read_sql(
    "SELECT ticker, entry_price, exit_price, exit_date, risk_amount, shares, exit_reason "
    "FROM wf_positions WHERE run_id LIKE ? AND exit_date IS NOT NULL",
    con, params=(RUN + '%',))
con.close()

for col in ('entry_price', 'exit_price', 'risk_amount', 'shares'):
    pos[col] = pd.to_numeric(pos[col], errors='coerce')

pos['r_mult']    = (pos['exit_price'] - pos['entry_price']) * pos['shares'] / pos['risk_amount']
pos['risk_per_share'] = pos['risk_amount'] / pos['shares']

band = pos[(pos['r_mult'] >= R_LOW) & (pos['r_mult'] <= R_HIGH)].copy()
print(f"Trades in [{R_LOW}R, {R_HIGH}R] band: {len(band)}")
print(f"  exit_reason breakdown:\n{band['exit_reason'].value_counts().to_string()}")
print()

records = []
missing = 0
for _, row in band.iterrows():
    path = os.path.join(CACHE, f"{row['ticker']}.parquet")
    if not os.path.exists(path):
        missing += 1
        continue
    df = pd.read_parquet(path)
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    df = df.sort_index()

    exit_dt = pd.Timestamp(row['exit_date'])
    future  = df[df.index > exit_dt].head(BARS)
    if len(future) < 5:   # not enough forward data
        continue

    closes        = future['close']
    max_close     = closes.max()
    final_close   = closes.iloc[-1]
    rps           = row['risk_per_share']  # 1R in price terms

    max_fwd_r   = (max_close   - row['exit_price']) / rps
    final_fwd_r = (final_close - row['exit_price']) / rps

    records.append({
        'ticker':      row['ticker'],
        'exit_date':   row['exit_date'],
        'exit_r':      round(row['r_mult'], 2),
        'max_fwd_R':   round(max_fwd_r, 2),    # best price reached in 50 bars (in R)
        'final_fwd_R': round(final_fwd_r, 2),  # price at bar 50 (in R)
        'n_fwd_bars':  len(future),
    })

if missing:
    print(f"(skipped {missing} trades — parquet not in cache)")

res = pd.DataFrame(records)
if res.empty:
    print("No data to analyse.")
    sys.exit()

print(f"Analysed {len(res)} trades ({BARS}-bar forward window)\n")

# ---------- aggregate ----------
continued_up   = res[res['max_fwd_R'] > 0]
continued_hard = res[res['max_fwd_R'] > 1.0]   # gained another full R
rolled_over    = res[res['final_fwd_R'] < 0]    # ended below exit price

print(f"Continued higher (any amount):  {len(continued_up)}  ({len(continued_up)/len(res)*100:.0f}%)")
print(f"Gained another +1R or more:     {len(continued_hard)}  ({len(continued_hard)/len(res)*100:.0f}%)")
print(f"Rolled over (below exit price): {len(rolled_over)}  ({len(rolled_over)/len(res)*100:.0f}%)")
print()
print(f"Avg max forward R (upside reached): {res['max_fwd_R'].mean():+.2f}R")
print(f"Avg final price at bar {BARS}:          {res['final_fwd_R'].mean():+.2f}R")
print()

# ---------- distribution of max forward R ----------
bins  = [-99, -1, 0, 0.5, 1.0, 2.0, 3.0, 99]
labels= ['< -1R', '-1R–0', '0–+0.5R', '+0.5–+1R', '+1–+2R', '+2–+3R', '> +3R']
res['max_bucket'] = pd.cut(res['max_fwd_R'], bins=bins, labels=labels)
print("Distribution of max forward price reached (next 50 bars):")
print(res['max_bucket'].value_counts().sort_index().to_string())
print()

# ---------- worst performers (rolled over the most) ----------
print("Bottom 10 (biggest drops after exit):")
print(res.nsmallest(10, 'final_fwd_R')[['ticker','exit_date','exit_r','max_fwd_R','final_fwd_R']].to_string(index=False))
print()
print("Top 10 (biggest missed upside):")
print(res.nlargest(10, 'max_fwd_R')[['ticker','exit_date','exit_r','max_fwd_R','final_fwd_R']].to_string(index=False))

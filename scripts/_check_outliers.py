from pathlib import Path
import random, numpy as np, pandas as pd

CACHE = Path(r"C:\Users\matth\trade-assistant\cache")
random.seed(42)
sample = random.sample(sorted(CACHE.glob("*.parquet")), 100)
mx = []
for p in sample:
    df = pd.read_parquet(p)
    if len(df) < 60 or "close" not in df.columns:
        continue
    c = df["close"].to_numpy(float)
    fr = c[10:] / c[:-10] - 1.0
    if len(fr):
        i = int(np.nanargmax(fr))
        mx.append((p.stem, fr[i], c[i], c[i + 10]))
mx.sort(key=lambda x: -x[1])
for t, r, a, b in mx[:8]:
    print(f"{t:6} max10dRet={r*100:10.1f}%  from {a:.4f} -> {b:.2f}")

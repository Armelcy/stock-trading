import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import variants as v
rows = []
for k in range(len(v.tickers)):
    free = 252
    for i in range(252, v.N - 2):
        if i < free or not v.S_[i, k]: continue
        r = v.trade(k, i, {})
        if r is None: continue
        rows.append((v.idx[i].year, r[1] - 1, r[0] - (i + 1), v.tickers[k], v.ATR[i, k], v.dist.values[i, k]))
        free = r[0] + 1
d = pd.DataFrame(rows, columns=["year", "r", "days", "t", "atr", "dist"])
print("n by year", d.groupby("year").size().to_dict())
d["vol_bucket"] = pd.qcut(d.atr, 3, labels=["low ATR", "mid ATR", "high ATR"])
g = d.groupby("vol_bucket", observed=True).agg(n=("r", "size"), win=("r", lambda x: (x > 0).mean() * 100),
        exp=("r", lambda x: x.mean() * 100), avgL=("r", lambda x: x[x <= 0].mean() * 100), hold=("days", "mean"), atr=("atr", "mean"))
g["atr"] *= 100
print(g.round(2).to_string())
print("ATR tercile cut points %:", (d.atr.quantile([1/3, 2/3]) * 100).round(2).tolist())
print("PFE-like low-vol names (ATR14 <= 1.8%) :", (d.atr <= 0.018).sum(), "trades, exp", round(d[d.atr <= 0.018].r.mean() * 100, 2), "win", round((d[d.atr <= 0.018].r > 0).mean() * 100, 1))
print("PFE trades in sim:", d[d.t == "PFE"][["year", "r", "days", "atr"]].round(3).to_string())
print("top-ranked only (closest to 52w high, dist<=1%) exp:", round(d[d.dist <= 0.01].r.mean() * 100, 2), "n", (d.dist <= 0.01).sum())

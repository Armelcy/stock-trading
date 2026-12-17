"""Exit-rule variants on the v4 shares-momentum signal. Baseline logic copied from research/shares_live_sim.py."""
import math, os, pickle, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import backtest as bt

HERE = os.path.dirname(os.path.abspath(__file__))
d = pickle.load(open(f"{HERE}/cache.pkl", "rb"))
px, earn = d["px"], d["earn"]
SLIP, MAX_HOLD = 0.0005, 60

tickers = [t for t in bt.TICKERS if t in px and len(px[t]) > 300]
idx = px["SPY"].index
f = lambda col: pd.DataFrame({t: px[t][col] for t in tickers}).reindex(idx)
close, high, opn, low, vol = f("Close"), f("High"), f("Open"), f("Low"), f("Volume").astype(float)
spy = px["SPY"]["Close"]
etf = {e: px[e]["Close"].reindex(idx) for e in set(bt.SECTOR_ETFS.values()) if e in px}
dist = (high.rolling(252).max() - close) / high.rolling(252).max()
vr = vol / vol.rolling(20).mean()
rs = close.pct_change(10).sub(spy.pct_change(10), axis=0)
etf_ok = pd.DataFrame({t: (etf[bt.SECTOR_ETFS[t]] > etf[bt.SECTOR_ETFS[t]].rolling(20).mean())
                       if bt.SECTOR_ETFS[t] in etf else False for t in tickers})
sig = ((dist <= 0.05) & (dist >= 0) & (vr >= 0.8) & (rs > 0) & etf_ok).mul(spy > spy.rolling(20).mean(), axis=0).astype(bool)
sig.iloc[:252] = False

# ATR(14) as % of close
prev = close.shift(1)
tr = pd.concat([(high - low), (high - prev).abs(), (low - prev).abs()]).groupby(level=0).max() if False else None
trv = np.maximum.reduce([(high - low).values, (high - prev).abs().values, (low - prev).abs().values])
atrp = pd.DataFrame(trv, index=idx, columns=tickers).rolling(14).mean() / close
rel20 = close.pct_change(20).sub(spy.pct_change(20), axis=0)

# earnings: flag close of the last trading day strictly before each report date
N = len(idx)
pre_earn = np.zeros((N, len(tickers)), dtype=bool)
dates = np.array([x.date() for x in idx])
for k, t in enumerate(tickers):
    for e in earn.get(t, []):
        j = np.searchsorted(dates, e) - 1      # last index with date < e
        if 0 <= j < N - 1:
            pre_earn[j, k] = True

C, O, S_, SCORE = close.values, opn.values, sig.values, (-dist).values
ATR, REL = atrp.values, rel20.values

def trade(k, i, cfg):
    e = i + 1
    last = min(e + MAX_HOLD, N - 1)
    if e >= N or not np.isfinite(O[e, k]):
        return None
    cost = O[e, k] * (1 + SLIP)
    trail = cfg.get("trail", 0.15)
    if cfg.get("atr_m"):
        a = ATR[i, k]
        trail = float(np.clip(cfg["atr_m"] * (a if np.isfinite(a) else 0.03), cfg.get("lo", 0.06), cfg.get("hi", 0.20)))
    peak = max(O[e, k], C[e, k])
    for j in range(e, last + 1):
        c = C[j, k]
        if not np.isfinite(c):
            continue
        peak = max(peak, c)
        ex = lambda: (j, c * (1 - SLIP) / cost)
        if j == last:
            return ex()
        if c <= peak * (1 - trail):
            return ex()
        held = j - e
        if cfg.get("stale_n") and held == cfg["stale_n"] and c / cost - 1 < cfg["stale_x"]:
            return ex()
        if cfg.get("rs_thr") is not None and held >= 10 and np.isfinite(REL[j, k]) and REL[j, k] < cfg["rs_thr"]:
            return ex()
        if cfg.get("earn") and pre_earn[j, k] and (cfg["earn"] == "all" or c / cost - 1 < cfg["earn"]):
            return ex()
    return last, 1.0

def run(cfg):
    rows = []
    for k in range(len(tickers)):
        free = 252
        for i in range(252, N - 2):
            if i < free or not S_[i, k]:
                continue
            r = trade(k, i, cfg)
            if r is None:
                continue
            rows.append((idx[i].year, r[1] - 1, r[0] - (i + 1), tickers[k]))
            free = r[0] + 1
    return pd.DataFrame(rows, columns=["year", "r", "days", "t"])

VARIANTS = [
    ("BASE  15% trail (live v4)", {}),
    ("1a    trail 10%", {"trail": 0.10}),
    ("1b    trail 8%", {"trail": 0.08}),
    ("1c    ATR-scaled trail 4xATR14 (6-20%)", {"atr_m": 4}),
    ("1d    ATR-scaled trail 5xATR14 (6-20%)", {"atr_m": 5}),
    ("2a    stale: day20 not >=+2% -> exit", {"stale_n": 20, "stale_x": 0.02}),
    ("2b    stale: day15 not >=0% -> exit", {"stale_n": 15, "stale_x": 0.0}),
    ("2c    stale: day30 not >=+3% -> exit", {"stale_n": 30, "stale_x": 0.03}),
    ("3a    RS decay: 20d rel vs SPY <0 -> exit", {"rs_thr": 0.0}),
    ("3b    RS decay: 20d rel vs SPY <-3% -> exit", {"rs_thr": -0.03}),
    ("4a    exit day before earnings (always)", {"earn": "all"}),
    ("4b    exit day before earnings if <+5%", {"earn": 0.05}),
]

def summ(df):
    ci = 1.96 * df.r.std() / math.sqrt(len(df)) * 100
    w, l = df.r[df.r > 0], df.r[df.r <= 0]
    perm = df.r.mean() / df.days.mean() * 21 * 100
    yr = df.groupby("year").r.mean().mul(100).round(1)
    return dict(n=len(df), win=(df.r > 0).mean() * 100, exp=df.r.mean() * 100, ci=ci,
                avgW=w.mean() * 100, avgL=l.mean() * 100, worst=df.r.min() * 100,
                hold=df.days.mean(), pm=perm, yrs=yr)

if __name__ == "__main__":
    print(f"{len(tickers)} tickers, {idx[252].date()} -> {idx[-1].date()}, earnings dates for {sum(1 for t in tickers if earn.get(t))} tickers, pre-earn flags {int(pre_earn.sum())}")
    res = {}
    for name, cfg in VARIANTS:
        df = run(cfg); res[name] = (df, summ(df))
    hdr = f"{'variant':44s} {'n':>4} {'win%':>5} {'exp%':>6} {'±CI':>5} {'avgW':>6} {'avgL':>6} {'worst':>6} {'hold':>5} {'%/mo':>5}  by year"
    print(hdr); print("-" * len(hdr))
    for name, (df, s) in res.items():
        ys = " ".join(f"{y}:{v:+.1f}" for y, v in s["yrs"].items())
        print(f"{name:44s} {s['n']:4d} {s['win']:5.1f} {s['exp']:+6.2f} {s['ci']:5.2f} {s['avgW']:+6.1f} {s['avgL']:+6.1f} {s['worst']:+6.1f} {s['hold']:5.0f} {s['pm']:+5.2f}  {ys}")
    pickle.dump({k: v[0] for k, v in res.items()}, open(f"{HERE}/results.pkl", "wb"))

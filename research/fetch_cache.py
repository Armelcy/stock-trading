import os, sys, pickle
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import backtest as bt
import yfinance as yf
S = os.path.dirname(os.path.abspath(__file__))
px = bt.load_prices(3)
earn = {}
for t in bt.TICKERS:
    try:
        d = yf.Ticker(t).get_earnings_dates(limit=20)
        earn[t] = sorted({x.date() for x in d.index}) if d is not None else []
    except Exception as e:
        earn[t] = []
        print("earn fail", t, str(e)[:60])
pickle.dump({"px": px, "earn": earn}, open(f"{S}/cache.pkl", "wb"))
print(len(px), "price series;", sum(1 for v in earn.values() if v), "tickers with earnings dates;",
      "sample", earn.get("PFE", [])[:6])

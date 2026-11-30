"""
Monte Carlo for the $10k goal under the live v4 rules (5 positions x 20%, 15% trailing stop, 60d max hold).

Step 1  replay the v4 rules over ~3y of history (shares_live_sim.py signals and exits), day by day at unit
        equity. This gives the strategy's DAILY return series, idle-cash days included, so regimes where the
        SPY filter says HOLD show up as flat stretches instead of being averaged away.
Step 2  stationary block bootstrap of that series (default mean block 20 trading days, so regime clustering
        survives; a trade-by-trade shuffle would understate the tails), 10,000 paths from the last close to the
        end date, with monthly deposits added on the first trading day of each month.
Step 3  read off the odds: P(>= $10k) by date, percentiles, and the monthly deposit needed for a given odds.

Run (needs network for Yahoo prices):
    uv run --no-project --with yfinance --with pandas --with numpy python research/goal_montecarlo.py
    ... --start-value 827.58 --deposit 500 --target 10000 --by 2027-06-30 --end 2027-12-31 --mode close

Read it as a reality check, not a forecast. Only ~3y of one market regime; the watchlist was picked in 2026
(survivorship), so the "half the edge" and "no edge" rows matter as much as the first. Not modeled: the current
open positions (MA, V, PFE) and unsettled-deposit cash drag.
"""
import argparse
import os
import sys
from datetime import date, timedelta

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)


# -- Step 1: daily strategy returns -------------------------------------------
def daily_returns(mode="close", frac=0.20, max_pos=5):
    """Replay the v4 rules at unit equity. Returns (returns, dates, avg_exposure, n_trades)."""
    import pandas as pd
    import shares_live_sim as sls  # downloads prices at import, builds the v4 signals

    C, O, S, SC, N = sls.C, sls.O, sls.S, sls.SCORE, sls.N
    Cf = pd.DataFrame(C).ffill().values          # last known close, for marking
    cash, eq_prev, pos = 1.0, 1.0, []
    rets, dates, expo, n_trades = [], [], [], 0

    def exits(d):
        nonlocal cash
        for p in [p for p in pos if p["x"] == d]:
            cash += p["alloc"] * p["ratio"]
            pos.remove(p)

    for d in range(253, N):
        if mode == "next_open":
            exits(d)                              # the 9:45 run sells at the open, then buys
        slots = max_pos - len(pos)
        if slots > 0:
            held = {p["k"] for p in pos}
            eq = cash + sum(p["alloc"] * Cf[d - 1, p["k"]] / p["cost"] for p in pos)
            for k in sorted((k for k in range(C.shape[1]) if S[d - 1, k] and k not in held),
                            key=lambda k: -SC[d - 1, k]):
                if slots <= 0 or cash <= 1e-9:
                    break
                r = sls.trade(k, d - 1, mode)
                if r is None:
                    continue
                alloc = min(frac * eq, cash)
                cash -= alloc
                pos.append({"k": k, "alloc": alloc, "cost": O[d, k] * (1 + sls.SHARE_SLIP),
                            "x": r[0], "ratio": r[1]})
                slots -= 1
                n_trades += 1
        if mode == "close":
            exits(d)                              # backstop / trailing exit at the close
        eq_now = cash + sum(p["alloc"] * Cf[d, p["k"]] / p["cost"] for p in pos)
        rets.append(eq_now / eq_prev - 1)
        expo.append(1 - cash / eq_now)
        dates.append(sls.idx[d].date())
        eq_prev = eq_now
    return np.array(rets), dates, float(np.mean(expo)), n_trades


# -- Step 2: bootstrap and wealth paths ----------------------------------------
def trading_days(start, end):
    from preflight import is_trading_day
    d, out = start + timedelta(days=1), []
    while d <= end:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def deposit_days(days, first_month):
    """Index of the first trading day of each month from first_month (date) onward."""
    seen, out = set(), []
    for i, d in enumerate(days):
        key = (d.year, d.month)
        if key >= (first_month.year, first_month.month) and key not in seen:
            seen.add(key)
            out.append(i)
    return out


def stationary_bootstrap(rets, n_days, n_paths, mean_block, rng):
    """Politis-Romano: continue the block with prob 1-1/L, else jump to a random day."""
    n, p = len(rets), 1.0 / mean_block
    idx = np.empty((n_paths, n_days), dtype=np.int64)
    idx[:, 0] = rng.integers(0, n, n_paths)
    for t in range(1, n_days):
        jump = rng.random(n_paths) < p
        idx[:, t] = np.where(jump, rng.integers(0, n, n_paths), (idx[:, t - 1] + 1) % n)
    return rets[idx]


def wealth_paths(R, w0, dep, dep_idx):
    """W_t = W_{t-1} (1 + R_t) + dep on deposit days (deposit lands after that day's return)."""
    W = np.empty_like(R)
    w = np.full(R.shape[0], float(w0))
    marks = set(dep_idx)
    for t in range(R.shape[1]):
        w = w * (1 + R[:, t])
        if t in marks:
            w = w + dep
        W[:, t] = w
    return W


def required_deposit(R, w0, dep_idx, target, t):
    """Per path: the monthly deposit that lands exactly on `target` at day t (wealth is linear in it)."""
    a = wealth_paths(R[:, :t + 1], w0, 0.0, dep_idx)[:, -1]
    b = wealth_paths(R[:, :t + 1], 0.0, 1.0, dep_idx)[:, -1]
    return np.maximum(0.0, (target - a) / b)


def required_constant_return(w0, dep, dep_idx, n_days, target):
    """Smallest constant daily return that lands on target at day n_days (bisection), as an annual rate."""
    lo, hi = -0.01, 0.10
    for _ in range(80):
        mid = (lo + hi) / 2
        w = wealth_paths(np.full((1, n_days), mid), w0, dep, [i for i in dep_idx if i < n_days])[0, -1]
        lo, hi = (mid, hi) if w < target else (lo, mid)
    return (1 + hi) ** 252 - 1


def window_returns(rets, n):
    """Cumulative return of every n-day window of the real history."""
    cum = np.concatenate([[1.0], np.cumprod(1 + rets)])
    return cum[n:] / cum[:-n] - 1


def max_drawdown(r):
    eq = np.cumprod(1 + r)
    return float(np.max(1 - eq / np.maximum.accumulate(eq)))


# -- Report --------------------------------------------------------------------
def report(rets, days, args, dates_hist, expo, n_trades):
    rng = np.random.default_rng(args.seed)
    n_days = len(days)
    dep_idx = deposit_days(days, date.fromisoformat(args.first_deposit))
    ix = lambda s: max(i for i, d in enumerate(days) if d <= date.fromisoformat(s))
    t_by, t_end = ix(args.by), n_days - 1
    mu = rets.mean()
    deposits_only = args.start_value + args.deposit * sum(1 for i in dep_idx if i <= t_by)
    print(f"History replayed: {dates_hist[0]} -> {dates_hist[-1]} ({len(rets)} days), {n_trades} trades, "
          f"avg exposure {expo:.0%}, exit={args.mode}")
    print(f"  daily mean {mu * 1e4:+.1f} bp, vol {rets.std() * 1e4:.0f} bp, "
          f"annualised {((1 + mu) ** 252 - 1):+.0%}, max drawdown {max_drawdown(rets):.0%}")
    print(f"Horizon: {days[0]} -> {days[-1]} ({n_days} sessions), start ${args.start_value:,.0f}, "
          f"+${args.deposit:,.0f} on {len(dep_idx)} month-starts, {args.paths:,} paths, "
          f"block {args.block}d, seed {args.seed}")
    print(f"Deposits alone reach ${deposits_only:,.0f} by {args.by}; goal ${args.target:,.0f}\n")
    checks = ["2026-12-31", "2027-03-31", args.by, args.end]
    if len(rets) > t_by + 1:
        w = window_returns(rets, t_by + 1)
        print(f"Real history, every {t_by + 1}-day window: worst {w.min():+.0%}, median {np.median(w):+.0%}, "
              f"best {w.max():+.0%}   (the strategy's own return, no deposits)")
    need = required_constant_return(args.start_value, args.deposit, dep_idx, t_by + 1, args.target)
    print(f"Constant return needed to hit ${args.target:,.0f} by {args.by} with these deposits: {need:+.0%} a year\n")
    for label, s in (("history as measured", 1.0), ("half the edge", 0.5), ("no edge (deposits + noise)", 0.0)):
        R = stationary_bootstrap(rets - (1 - s) * mu, n_days, args.paths, args.block, rng)
        W = wealth_paths(R, args.start_value, args.deposit, dep_idx)
        hit = np.maximum.accumulate(W, axis=1) >= args.target
        print(f"== {label}")
        print(f"  {'date':<11}{'p5':>9}{'p25':>9}{'median':>9}{'p75':>9}{'p95':>9}   P(>= target)")
        for c in checks:
            t = ix(c)
            q = np.percentile(W[:, t], [5, 25, 50, 75, 95])
            print(f"  {c:<11}" + "".join(f"{v:>9,.0f}" for v in q) + f"   {(W[:, t] >= args.target).mean():>6.1%}"
                  + (f"  (ever by then {hit[:, t].mean():.1%})" if c in (args.by, args.end) else ""))
        eq = np.cumprod(1 + R, axis=1)                   # the strategy alone, deposits excluded
        dd = (1 - eq / np.maximum.accumulate(eq, axis=1)).max(axis=1)
        print(f"  P(below deposits-only at {args.by}): {(W[:, t_by] < deposits_only).mean():.0%}   "
              f"P(strategy drawdown over 20% at some point): {(dd > 0.20).mean():.0%}")
        d = required_deposit(R, args.start_value, dep_idx, args.target, t_by)
        print(f"  monthly deposit needed to reach ${args.target:,.0f} by {args.by}:  "
              f"50% odds ${np.percentile(d, 50):,.0f}   80% odds ${np.percentile(d, 80):,.0f}   "
              f"90% odds ${np.percentile(d, 90):,.0f}\n")
    # Sanity: the same maths on the real history, overlapping windows (no resampling).
    if len(rets) > t_by + 1:
        starts = range(0, len(rets) - t_by - 1, 5)
        fin = []
        for s0 in starts:
            R = rets[s0:s0 + t_by + 1][None, :]
            fin.append(wealth_paths(R, args.start_value, args.deposit, [i for i in dep_idx if i <= t_by])[0, -1])
        fin = np.array(fin)
        print(f"== check: real-history windows ({len(fin)}, overlapping) at {args.by}: "
              f"median ${np.median(fin):,.0f}, p10 ${np.percentile(fin, 10):,.0f}, "
              f"p90 ${np.percentile(fin, 90):,.0f}, P(>= target) {(fin >= args.target).mean():.0%}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start-value", type=float, default=827.58)
    ap.add_argument("--deposit", type=float, default=500.0)
    ap.add_argument("--first-deposit", default="2026-12-01")
    ap.add_argument("--target", type=float, default=10_000.0)
    ap.add_argument("--from", dest="from_", default="2026-11-30", help="last known close date")
    ap.add_argument("--by", default="2027-06-30")
    ap.add_argument("--end", default="2027-12-31")
    ap.add_argument("--mode", choices=["close", "next_open"], default="close")
    ap.add_argument("--paths", type=int, default=10_000)
    ap.add_argument("--block", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1130)
    args = ap.parse_args()
    rets, dates_hist, expo, n_trades = daily_returns(args.mode)
    days = trading_days(date.fromisoformat(args.from_), date.fromisoformat(args.end))
    report(rets, days, args, dates_hist, expo, n_trades)


if __name__ == "__main__":
    main()

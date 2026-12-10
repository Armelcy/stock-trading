"""
Paper playbook tracker -- PRETEND option trades taken from the stock screening
playbook (research/playbook/screening-playbook.md), never sent to Robinhood.

Question it answers: does the playbook's method (pattern -> sector -> three-test
screen -> near-the-money call) make money after real option costs? Each playbook
run appends its finalists to research/playbook_picks.json with the ask it priced
them at. This script marks every open pick at the BID each evening, and scores it
against simply owning the stock over the same days.

Rules are fixed BEFORE the first entry (playbook Step 8), so they cannot drift:
  take profit +80% of cost | stop -50% of cost | settle at intrinsic on expiry day
Marked at the bid; penalty-spread fallback when Yahoo has no after-hours quote
(see paper_options.quote).

Runs after paper_options.py in GitHub Actions. Writes data.json["paper_playbook"].
The executor and backstop must ignore this block.

Usage: python3 paper_playbook.py
"""

import json
import os
from datetime import date, datetime

import yfinance as yf

from paper_options import quote
from screener import ET, load_data, write_data

ROOT       = os.path.dirname(os.path.abspath(__file__))
PICKS_JSON = os.path.join(ROOT, "research", "playbook_picks.json")
TAKE_PROFIT = 0.80
STOP_LOSS   = -0.50


def evaluate(pos, today, bid, spot):
    """(reason, exit_price) when the paper call should close, else (None, None).
    bid is None when there is no usable quote; spot is the latest close (or None)."""
    dte = (date.fromisoformat(pos["expiry"]) - today).days
    if dte <= 0:
        if spot is None:
            return None, None
        return "expired", round(max(spot - pos["strike"], 0.0), 2)
    if bid is None or bid <= 0:
        return None, None
    ret = bid / pos["entry"] - 1
    if ret >= TAKE_PROFIT:
        return "take profit +80%", round(bid, 2)
    if ret <= STOP_LOSS:
        return "stop -50%", round(bid, 2)
    return None, None


def last_close(ticker):
    try:
        hist = yf.Ticker(ticker).history(period="5d")
        return float(hist["Close"].iloc[-1]) if len(hist) else None
    except Exception as e:
        print(f"  {ticker}: close unavailable ({e})")
        return None


def summarize(closed):
    n = len(closed)
    return {
        "trades": n,
        "wins": sum(1 for t in closed if t["pnl"] > 0),
        "total_pnl": round(sum(t["pnl"] for t in closed), 2),
        "avg_ret_pct": round(sum(t["exit"] / t["entry"] - 1 for t in closed) / n * 100, 1) if n else None,
        "avg_stock_ret_pct": round(sum(t["stock_ret_pct"] for t in closed) / n, 1) if n else None,
    }


def main():
    data = load_data()
    today = datetime.now(ET).date()
    book = data.setdefault("paper_playbook", {
        "note": "PAPER ONLY - pretend trades, never placed. Executor must ignore.",
        "started": today.isoformat(), "open": [], "closed": [],
    })

    with open(PICKS_JSON) as f:
        picks = json.load(f)
    known = {p["id"] for p in book["open"] + book["closed"]}
    for pick in picks:
        if pick["id"] not in known and pick["opened"] <= today.isoformat():
            book["open"].append(dict(pick, breakeven=round(pick["strike"] + pick["entry"], 2)))
            print(f"  PLAYBOOK ENTRY {pick['ticker']} {pick['strike']}C {pick['expiry']} @ {pick['entry']}")

    still_open = []
    for pos in book["open"]:
        spot = last_close(pos["ticker"])
        q = quote(pos["ticker"], pos["expiry"], pos["strike"])
        bid = q[0] if q else None
        if spot:
            pos.update(last_stock=round(spot, 2),
                       stock_ret_pct=round((spot / pos["stock_entry"] - 1) * 100, 1))
        if bid and bid > 0:
            pos.update(last_bid=round(bid, 2), last_marked=today.isoformat(),
                       ret_pct=round((bid / pos["entry"] - 1) * 100, 1))
        reason, exit_px = evaluate(pos, today, bid, spot)
        if reason:
            pos.update(closed=today.isoformat(), exit=exit_px, reason=reason,
                       pnl=round((exit_px - pos["entry"]) * 100, 2),
                       ret_pct=round((exit_px / pos["entry"] - 1) * 100, 1))
            book["closed"].append(pos)
            print(f"  PLAYBOOK EXIT {pos['ticker']} {pos['strike']}C: {reason}, {pos['pnl']:+.2f}")
        else:
            still_open.append(pos)
            print(f"  playbook {pos['ticker']} {pos['strike']}C: {pos.get('ret_pct')}% (stock {pos.get('stock_ret_pct')}%)")
    book["open"] = still_open
    book["summary"] = summarize(book["closed"])
    write_data(data)


if __name__ == "__main__":
    main()

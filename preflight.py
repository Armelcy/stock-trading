#!/usr/bin/env python3
"""Pre-trade gate for the v4 executor. Standard library only, no network.

The executor's rules live in prose (CLAUDE.md + trigger prompt). This script is
the mechanical version of the ENTRY rules, so a stale prompt or a misread
number cannot place an order the rules forbid. It only reads files and prints
a verdict; it never trades and never writes data.json.

    python3 preflight.py plan  --data web/data.json --broker broker.json
    python3 preflight.py check --data web/data.json --broker broker.json --orders orders.json
    python3 preflight.py check --data web/data.json --broker broker.json --buy NVDA=165.51
    add --json for machine output, --now "2026-11-30 09:45" to pin the clock (New York time)

`plan` walks data.json `opportunities` in the screener's order, sizes each entry
and runs it through the same checks as `check`. Place ONLY what it prints PASS.
`check` validates orders the executor built itself.

broker.json is the executor's Robinhood snapshot, taken just before the call:
    {"account_number": "458198728", "as_of": "2026-11-30T14:45:10Z",
     "total_value": 827.58, "buying_power": 531.48,
     "positions": [{"symbol": "MA", "quantity": 0.152692}],
     "orders_today": [{"symbol": "NVDA", "side": "buy", "state": "filled"}]}
Numbers may be strings (Robinhood returns them that way). Every key above is
required; a missing or malformed one blocks every entry (fail closed).

orders.json: a list (or {"orders": [...]}) of
    {"symbol": "NVDA", "side": "buy", "type": "market", "notional": 165.51}

Blocks, for every entry (any one blocks all of them):
  account    snapshot is not account 458198728
  snapshot   as_of missing, has no timezone, is in the future or is over 15 minutes old
  broker     total_value / buying_power / positions / orders_today missing or invalid
  hours      not inside a regular NYSE session (holidays and 1 PM early closes known)
  freshness  briefing.signal_date is not the last completed session
  signal     briefing.action is not BUY
  breaker    circuit_breaker.active, or value < 0.80 x hwm, or last 4 v4 trades all losses
Blocks, per order:
  format     not a plain equity symbol, not a buy, not a market order, not a bare
             notional (no quantity / limit / stop), notional not a positive number
  pick       ticker is not in the screener's current opportunities
  held       already held (broker OR data.json), bought today, or twice in the batch
  slots      would be the 6th position
  size       under $25, or over min(20% of total_value, remaining buying_power)

Sells are never blocked: exits always run. A sell order is reported as EXIT and
only its symbol is checked.

Exit codes: 0 all entries PASS (or plan found nothing to buy) | 1 something BLOCKED
| 2 bad input or internal error (treat as BLOCK).

Calendar: NYSE rules are computed (no table to expire). A surprise closure, such
as a day of national mourning, is unknown; the broker rejects those orders anyway.
"""
import argparse
import json
import math
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

try:
    ET = ZoneInfo("America/New_York")
except Exception as e:  # noqa: BLE001 -- no tz database (pip install tzdata): never guess the clock
    print(f"ERROR {type(e).__name__}: no America/New_York timezone data -- treat as BLOCK")
    sys.exit(2)

ACCOUNT         = "458198728"
STRATEGY        = "shares_momentum_v4"
V4_START        = "2026-10-15"
MAX_POSITIONS   = 5
POSITION_FRAC   = 0.20
MIN_ORDER_USD   = 25.0
BREAKER_HWM     = 0.80
BREAKER_LOSSES  = 4
SNAPSHOT_MAX_AGE = timedelta(minutes=15)
SNAPSHOT_MAX_AHEAD = timedelta(minutes=2)
NOT_PLACED      = {"canceled", "cancelled", "rejected", "failed", "expired"}   # anything else counts
SYMBOL_RE       = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


# -- NYSE calendar -------------------------------------------------------------
def _easter(y):
    a = y % 19
    b, c = divmod(y, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(y, month, day + 1)


def _nth_weekday(y, month, weekday, n):
    d = date(y, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(y, month, weekday):
    d = date(y + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d):
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def holidays(y):
    h = {
        _nth_weekday(y, 1, 0, 3),            # Martin Luther King Jr. Day
        _nth_weekday(y, 2, 0, 3),            # Washington's Birthday
        _easter(y) - timedelta(days=2),      # Good Friday
        _last_weekday(y, 5, 0),              # Memorial Day
        _observed(date(y, 7, 4)),            # Independence Day
        _nth_weekday(y, 9, 0, 1),            # Labor Day
        _nth_weekday(y, 11, 3, 4),           # Thanksgiving
        _observed(date(y, 12, 25)),          # Christmas
    }
    if y >= 2022:
        h.add(_observed(date(y, 6, 19)))     # Juneteenth
    ny = date(y, 1, 1)
    if ny.weekday() != 5:                    # a Saturday Jan 1 is NOT observed on Dec 31
        h.add(_observed(ny))
    return h


def is_trading_day(d):
    return d.weekday() < 5 and d not in holidays(d.year)


def session_close(d):
    day_after_thanksgiving = _nth_weekday(d.year, 11, 3, 4) + timedelta(days=1)
    early = (d == day_after_thanksgiving
             or (d.month == 12 and d.day == 24)
             or (d.month == 7 and d.day == 3 and date(d.year, 7, 4).weekday() < 5))
    return time(13, 0) if early else time(16, 0)


def last_completed_session(now_et):
    d = now_et.date()
    if is_trading_day(d) and now_et.time() >= session_close(d):
        return d
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def in_session(now_et):
    d = now_et.date()
    return is_trading_day(d) and time(9, 30) <= now_et.time() < session_close(d)


# -- Parsing helpers -----------------------------------------------------------
def num(v):
    """float, or None for bool / NaN / inf / non-numeric (bool is an int in Python)."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def sym_of(v):
    return v.strip().upper() if isinstance(v, str) else ""


def parse_time(v):
    if not isinstance(v, str):
        return None
    try:
        return datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def money(x):
    return f"${x:,.2f}"


# -- The gate ------------------------------------------------------------------
class Gate:
    """Parses the inputs once, runs the checks every entry shares, then checks
    entries one at a time as if each PASS had filled (slots and cash shrink)."""

    def __init__(self, data, broker, now):
        self.blocks = []     # reasons that block every entry
        self.warnings = []
        self.now = now.astimezone(ET)
        self.data = data if isinstance(data, dict) else {}
        self.broker = broker if isinstance(broker, dict) else {}
        self.held = set()
        self.bought_today = set()
        self.accepted = set()
        self.tv = self.bp = None
        self.opps = set()
        self.opp_order = []
        self.notes = []
        if not isinstance(data, dict):
            self.blocks.append("data: data.json is not an object")
        if not isinstance(broker, dict):
            self.blocks.append("broker: snapshot is not an object")
        self._broker_checks()
        self._clock_checks()
        self._signal_checks()
        self._breaker_checks()
        self._drift_warnings()

    # ---- shared checks
    def _broker_checks(self):
        b = self.broker
        acct = b.get("account_number")
        if str(acct).strip() != ACCOUNT:
            self.blocks.append(f"account: snapshot account is {str(acct)[:20]!r}, not {ACCOUNT}")
        as_of = parse_time(b.get("as_of"))
        if as_of is None:
            self.blocks.append("snapshot: as_of missing or unparseable")
        elif as_of.tzinfo is None:
            self.blocks.append("snapshot: as_of has no timezone")
        else:
            age = self.now - as_of.astimezone(ET)
            if age > SNAPSHOT_MAX_AGE:
                self.blocks.append(f"snapshot: {int(age.total_seconds() // 60)} min old (max 15)")
            elif age < -SNAPSHOT_MAX_AHEAD:
                self.blocks.append("snapshot: as_of is in the future")
        tv, bp = num(b.get("total_value")), num(b.get("buying_power"))
        if tv is None or tv <= 0:
            self.blocks.append("broker: total_value missing or not positive")
        else:
            self.tv = tv
        if bp is None or bp < 0:
            self.blocks.append("broker: buying_power missing or negative")
        else:
            self.bp = bp
        pos = b.get("positions")
        if not isinstance(pos, list):
            self.blocks.append("broker: positions missing (cannot tell what is held)")
        else:
            for p in pos:
                if not isinstance(p, dict):
                    self.blocks.append("broker: a positions entry is not an object")
                    continue
                s, q = sym_of(p.get("symbol") or p.get("ticker")), num(p.get("quantity"))
                if not s or q is None:
                    self.blocks.append(f"broker: unreadable position {str(p)[:60]!r}")
                elif q > 0:
                    self.held.add(s)
        orders = b.get("orders_today")
        if not isinstance(orders, list):
            self.blocks.append("broker: orders_today missing (cannot rule out a duplicate buy)")
        else:
            for o in orders:
                if not isinstance(o, dict):
                    self.blocks.append("broker: an orders_today entry is not an object")
                    continue
                state = str(o.get("state", "")).strip().lower()
                if (str(o.get("side", "")).strip().lower() == "buy"
                        and state not in NOT_PLACED):
                    self.bought_today.add(sym_of(o.get("symbol")))
        # data.json open positions count too: a record Robinhood no longer shows
        # may be a manual sale, but treating it as held is the safe direction.
        dpos = self.data.get("positions")
        if isinstance(dpos, list):
            recorded = set()
            for p in dpos:
                if isinstance(p, dict) and p.get("status") == "open":
                    s = sym_of(p.get("ticker"))
                    if s:
                        recorded.add(s)
            if isinstance(pos, list):
                for s in sorted(recorded - self.held):
                    self.warnings.append(f"reconcile: {s} open in data.json but not at Robinhood")
                for s in sorted(self.held - recorded):
                    self.warnings.append(f"reconcile: {s} held at Robinhood but not open in data.json")
            self.held |= recorded
        else:
            self.blocks.append("data: positions missing")

    def _clock_checks(self):
        if not in_session(self.now):
            self.blocks.append(f"hours: {self.now:%a %Y-%m-%d %H:%M} ET is outside a regular NYSE session")

    def _signal_checks(self):
        brief = self.data.get("briefing")
        if not isinstance(brief, dict):
            self.blocks.append("freshness: briefing missing")
            return
        sd = brief.get("signal_date")
        want = last_completed_session(self.now).isoformat()
        if not isinstance(sd, str):
            self.blocks.append("freshness: briefing.signal_date missing")
        elif sd != want:
            self.blocks.append(f"freshness: signal_date {sd[:20]!r} is not the last completed session {want}")
        if brief.get("action") != "BUY":
            self.blocks.append(f"signal: briefing.action is {str(brief.get('action'))[:40]!r}, not BUY")
        opps = self.data.get("opportunities")
        if not isinstance(opps, list):
            self.blocks.append("signal: opportunities missing")
        else:
            for o in opps:
                s = sym_of(o.get("ticker")) if isinstance(o, dict) else ""
                if s and s not in self.opps:
                    self.opps.add(s)
                    self.opp_order.append(s)

    def _breaker_checks(self):
        cb = self.data.get("circuit_breaker")
        if not isinstance(cb, dict) or not isinstance(cb.get("active"), bool):
            self.blocks.append("breaker: circuit_breaker.active missing or not true/false")
        elif cb["active"]:
            self.blocks.append(f"breaker: circuit breaker is active ({str(cb.get('reason'))[:80]!r})")
        port = self.data.get("portfolio")
        hwm = num(port.get("hwm")) if isinstance(port, dict) else None
        if hwm is None or hwm <= 0:
            self.blocks.append("breaker: portfolio.hwm missing or invalid")
        elif self.tv is not None and self.tv < BREAKER_HWM * hwm:
            self.blocks.append(
                f"breaker: value {money(self.tv)} is under {BREAKER_HWM:.0%} of hwm {money(hwm)}")
        hist = self.data.get("trade_history")
        if not isinstance(hist, list):
            self.blocks.append("breaker: trade_history missing")
            return
        v4 = [t for t in hist if is_v4_trade(t)]
        v4.sort(key=lambda t: str(t.get("closed_at") or t.get("date") or ""))
        last = v4[-BREAKER_LOSSES:]
        pnls = [num(t.get("pnl")) for t in last]
        if any(p is None for p in pnls):
            self.warnings.append("breaker: a recent v4 trade has no readable pnl")
        elif len(last) == BREAKER_LOSSES and all(p < 0 for p in pnls):
            self.blocks.append(f"breaker: last {BREAKER_LOSSES} v4 trades are all losses")

    def _drift_warnings(self):
        st = self.data.get("strategy")
        if not isinstance(st, dict):
            self.warnings.append("config: data.json strategy block missing")
            return
        if st.get("max_positions") != MAX_POSITIONS or num(st.get("position_frac")) != POSITION_FRAC:
            self.warnings.append(
                f"config: data.json strategy says {st.get('max_positions')} x {st.get('position_frac')},"
                f" preflight enforces {MAX_POSITIONS} x {POSITION_FRAC}")
        port = self.data.get("portfolio")
        cur = num(port.get("current_balance")) if isinstance(port, dict) else None
        if cur and self.tv and abs(cur - self.tv) / self.tv > 0.05:
            self.warnings.append(
                f"reconcile: data.json balance {money(cur)} vs Robinhood {money(self.tv)} (over 5% apart)")

    # ---- sizing
    def max_notional(self):
        """Largest entry the rules allow right now (cents, rounded down)."""
        if self.tv is None or self.bp is None:
            return 0.0
        return math.floor(min(POSITION_FRAC * self.tv, self.bp) * 100 + 1e-9) / 100

    # ---- per order
    def check(self, order):
        res = {"symbol": None, "side": None, "notional": None, "verdict": "BLOCK", "reasons": []}
        if not isinstance(order, dict):
            res["reasons"].append("format: order is not an object")
            return res
        sym = sym_of(order.get("symbol"))
        res["symbol"] = sym or None
        side = str(order.get("side", "")).strip().lower()
        res["side"] = side or None
        if not SYMBOL_RE.match(sym):
            res["reasons"].append(f"format: {str(order.get('symbol'))[:20]!r} is not a plain equity symbol")
            return res
        if side == "sell":
            res["verdict"] = "EXIT"
            res["note"] = "exits are never gated"
            return res
        r = res["reasons"]
        if side != "buy":
            r.append(f"format: side {str(order.get('side'))[:20]!r} is not buy")
        otype = str(order.get("type", "market")).strip().lower()
        if otype != "market":
            r.append(f"format: type {otype[:20]!r}; entries are market orders")
        tif = str(order.get("time_in_force", "gfd")).strip().lower()
        if tif not in ("gfd", "day"):
            r.append(f"format: time_in_force {tif[:20]!r}; entries are day orders")
        for k in ("quantity", "qty", "limit_price", "stop_price"):
            if order.get(k) is not None:
                r.append(f"format: {k} given; entries use notional only")
        n = num(order.get("notional"))
        if n is None or n <= 0:
            r.append("format: notional missing or not a positive number")
        else:
            res["notional"] = n
        r.extend(self.blocks)
        if sym not in self.opps:
            r.append(f"pick: {sym} is not in the screener's current opportunities")
        if sym in self.accepted:
            r.append(f"held: {sym} appears twice in this batch")
        elif sym in self.held:
            r.append(f"held: {sym} is already a position")
        if sym in self.bought_today:
            r.append(f"held: a buy of {sym} was already placed today")
        if len(self.held) + len(self.accepted) >= MAX_POSITIONS:
            r.append(f"slots: {MAX_POSITIONS} positions already")
        cap = self.max_notional()
        if n is not None and n > 0:
            if n < MIN_ORDER_USD:
                r.append(f"size: {money(n)} is under the {money(MIN_ORDER_USD)} minimum")
            if n > cap + 0.005:
                r.append(f"size: {money(n)} is over the cap {money(cap)}"
                         f" (20% of {money(self.tv or 0)}, buying power {money(self.bp or 0)})")
        res["max_notional"] = cap
        if not r:
            res["verdict"] = "PASS"
            self.accepted.add(sym)
            self.bp -= n
        return res


def is_v4_trade(t):
    if not isinstance(t, dict) or t.get("status", "closed") != "closed":
        return False
    if t.get("strategy") is not None:
        return t["strategy"] == STRATEGY
    if any(k in t for k in ("contracts", "direction", "strike", "expiry")):
        return False          # an option trade from before v4
    return str(t.get("closed_at") or t.get("date") or "") >= V4_START


# -- Modes ---------------------------------------------------------------------
def run_check(data, broker, orders, now):
    gate = Gate(data, broker, now)
    results = [gate.check(o) for o in orders]
    return gate, results


def run_plan(data, broker, now):
    gate = Gate(data, broker, now)
    results = []
    if gate.blocks:
        return gate, results
    for sym in gate.opp_order:
        if sym in gate.held or sym in gate.bought_today:
            continue
        if len(gate.held) + len(gate.accepted) >= MAX_POSITIONS:
            gate.notes.append(f"all {MAX_POSITIONS} slots are full")
            break
        if gate.max_notional() < MIN_ORDER_USD:
            gate.notes.append(f"buying power left {money(gate.bp)} funds no entry"
                              f" (minimum {money(MIN_ORDER_USD)})")
            break
        order = {"symbol": sym, "side": "buy", "type": "market",
                 "notional": gate.max_notional()}
        results.append(gate.check(order))
    # Belt and braces: the passing orders must also pass as one batch on a clean gate.
    passed = [{"symbol": r["symbol"], "side": "buy", "notional": r["notional"]}
              for r in results if r["verdict"] == "PASS"]
    again = Gate(data, broker, now)
    if [x["verdict"] for x in (again.check(o) for o in passed)] != ["PASS"] * len(passed):
        raise RuntimeError("plan failed its own re-check")
    return gate, results


# -- Output --------------------------------------------------------------------
def render(mode, gate, results):
    lines = []
    for b in gate.blocks:
        lines.append(f"GATE  {b}")
    for w in gate.warnings:
        lines.append(f"WARN  {w}")
    for n in gate.notes:
        lines.append(f"NOTE  {n}")
    for r in results:
        if r["verdict"] == "PASS":
            lines.append(f"PASS  buy {r['symbol']} {money(r['notional'])}")
        elif r["verdict"] == "EXIT":
            lines.append(f"EXIT  {r['symbol']} sell, not gated")
        else:
            own = [x for x in r["reasons"] if x not in gate.blocks]
            lines.append(f"BLOCK {r['symbol'] or '?'}: " + ("; ".join(own) or "see GATE lines"))
    if mode == "plan" and not results:
        lines.append("NO ENTRIES: " + ("gated, see above" if gate.blocks else "nothing to buy"))
    return "\n".join(lines)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def parse_now(s):
    if not s:
        return datetime.now(timezone.utc)
    dt = parse_time(s.replace(" ", "T", 1))
    if dt is None:
        raise ValueError(f"cannot parse --now {s!r}")
    return dt if dt.tzinfo else dt.replace(tzinfo=ET)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pre-trade gate for the v4 executor")
    ap.add_argument("mode", choices=["plan", "check"])
    ap.add_argument("--data", default="web/data.json")
    ap.add_argument("--broker", required=True)
    ap.add_argument("--orders")
    ap.add_argument("--buy", action="append", default=[], metavar="SYMBOL=USD")
    ap.add_argument("--now")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        data, broker, now = load_json(args.data), load_json(args.broker), parse_now(args.now)
        orders = []
        if args.mode == "check":
            if args.orders:
                o = load_json(args.orders)
                orders = o.get("orders") if isinstance(o, dict) else o
                if not isinstance(orders, list):
                    raise ValueError("orders file is not a list")
            for b in args.buy:
                s, _, n = b.partition("=")
                orders.append({"symbol": s, "side": "buy", "type": "market", "notional": n})
            if not orders:
                raise ValueError("check needs --orders or --buy")
        gate, results = (run_plan(data, broker, now) if args.mode == "plan"
                         else run_check(data, broker, orders, now))
    except Exception as e:  # noqa: BLE001 -- every failure must read as BLOCK
        msg = f"ERROR {type(e).__name__}: {e} -- treat as BLOCK"
        print(json.dumps({"ok": False, "error": msg}) if args.json else msg)
        return 2
    blocked = any(r["verdict"] == "BLOCK" for r in results) or (args.mode == "plan" and gate.blocks)
    if args.json:
        print(json.dumps({"ok": not blocked, "gate_blocks": gate.blocks, "warnings": gate.warnings,
                          "max_notional": gate.max_notional(), "results": results}, indent=1))
    else:
        print(render(args.mode, gate, results))
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())

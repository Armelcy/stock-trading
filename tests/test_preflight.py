"""Offline tests for preflight.py.   python3 -m unittest discover -s tests -v"""
import copy
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import preflight as pf  # noqa: E402

NOW = pf.parse_now("2026-11-30 09:45")          # Monday, executor time; last session = Fri Nov 27


def base_data():
    return {
        "briefing": {"signal_date": "2026-11-27", "action": "BUY"},
        "opportunities": [{"ticker": "NVDA"}, {"ticker": "AAPL"}, {"ticker": "COST"},
                          {"ticker": "HD"}, {"ticker": "GE"}],
        "positions": [
            {"ticker": "PFE", "status": "closed", "contracts": 3},
            {"ticker": "MA", "status": "open", "strategy": pf.STRATEGY, "quantity": 0.15},
            {"ticker": "V", "status": "open", "strategy": pf.STRATEGY, "quantity": 0.23},
        ],
        "trade_history": [],
        "portfolio": {"hwm": 837.67, "current_balance": 827.58},
        "circuit_breaker": {"active": False, "reason": None},
        "strategy": {"max_positions": 5, "position_frac": 0.2},
        "paper_options": {"positions": [{"ticker": "NVDA", "status": "open"}]},
    }


def base_broker():
    return {
        "account_number": "458198728", "as_of": "2026-11-30T14:44:30Z",
        "total_value": 827.58, "buying_power": 531.48,
        "positions": [{"symbol": "MA", "quantity": "0.152692"}, {"symbol": "V", "quantity": "0.235618"}],
        "orders_today": [],
    }


def buy(sym, n, **kw):
    return {"symbol": sym, "side": "buy", "type": "market", "notional": n, **kw}


_UNSET = object()


def check(orders, data=_UNSET, broker=_UNSET, now=NOW):
    data = base_data() if data is _UNSET else data
    broker = base_broker() if broker is _UNSET else broker
    return pf.run_check(data, broker, orders, now)


def verdicts(res):
    return [r["verdict"] for r in res]


def has(res, text, i=0):
    return any(text in r for r in res[i]["reasons"])


class Calendar(unittest.TestCase):
    def test_known_closures(self):
        closed = {
            2022: ["2022-01-17", "2022-02-21", "2022-04-15", "2022-05-30", "2022-06-20",
                   "2022-07-04", "2022-09-05", "2022-11-24", "2022-12-26"],
            2024: ["2024-01-01", "2024-01-15", "2024-02-19", "2024-03-29", "2024-05-27",
                   "2024-06-19", "2024-07-04", "2024-09-02", "2024-11-28", "2024-12-25"],
            2025: ["2025-01-01", "2025-01-20", "2025-02-17", "2025-04-18", "2025-05-26",
                   "2025-06-19", "2025-07-04", "2025-09-01", "2025-11-27", "2025-12-25"],
            2026: ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
                   "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"],
            2027: ["2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
                   "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"],
        }
        for y, days in closed.items():
            self.assertEqual(sorted(days), sorted(d.isoformat() for d in pf.holidays(y)), y)

    def test_saturday_new_year_is_not_observed_on_dec_31(self):
        self.assertTrue(pf.is_trading_day(date(2021, 12, 31)))   # Jan 1 2022 was a Saturday
        self.assertTrue(pf.is_trading_day(date(2027, 12, 31)))   # Jan 1 2028 is a Saturday

    def test_easter_dates(self):
        self.assertEqual(pf._easter(2025), date(2025, 4, 20))
        self.assertEqual(pf._easter(2026), date(2026, 4, 5))
        self.assertEqual(pf._easter(2027), date(2027, 3, 28))
        self.assertEqual(pf._easter(2038), date(2038, 4, 25))    # the latest possible Easter

    def test_early_closes(self):
        early = [date(2026, 11, 27), date(2026, 12, 24), date(2024, 7, 3), date(2023, 7, 3)]
        for d in early:
            self.assertEqual(pf.session_close(d).hour, 13, d)
        for d in [date(2026, 11, 30), date(2026, 7, 2), date(2027, 7, 2)]:
            self.assertEqual(pf.session_close(d).hour, 16, d)

    def test_last_completed_session(self):
        f = lambda s: pf.last_completed_session(pf.parse_now(s))
        self.assertEqual(f("2026-11-30 09:45"), date(2026, 11, 27))   # Monday morning -> Friday
        self.assertEqual(f("2026-12-01 09:45"), date(2026, 11, 30))
        self.assertEqual(f("2026-12-01 16:00"), date(2026, 12, 1))    # after the close, today counts
        self.assertEqual(f("2026-12-01 15:59"), date(2026, 11, 30))
        self.assertEqual(f("2026-11-27 13:00"), date(2026, 11, 27))   # early-close day
        self.assertEqual(f("2026-11-27 12:59"), date(2026, 11, 25))   # Thanksgiving skipped
        self.assertEqual(f("2026-11-28 12:00"), date(2026, 11, 27))   # Saturday
        self.assertEqual(f("2026-04-06 09:45"), date(2026, 4, 2))     # after Good Friday

    def test_in_session(self):
        f = lambda s: pf.in_session(pf.parse_now(s))
        self.assertTrue(f("2026-11-30 09:30"))
        self.assertFalse(f("2026-11-30 09:29"))
        self.assertFalse(f("2026-11-30 16:00"))
        self.assertFalse(f("2026-11-27 13:00"))
        self.assertFalse(f("2026-11-26 10:00"))      # Thanksgiving
        self.assertFalse(f("2026-11-29 10:00"))      # Sunday

    def test_daylight_saving_clock(self):
        # 14:45Z is 9:45 ET in winter but 10:45 ET in summer; the gate must follow New York time.
        winter = datetime(2026, 12, 1, 14, 45, tzinfo=timezone.utc)
        summer = datetime(2026, 6, 2, 13, 45, tzinfo=timezone.utc)
        self.assertEqual(winter.astimezone(pf.ET).hour, 9)
        self.assertEqual(summer.astimezone(pf.ET).hour, 9)
        self.assertTrue(pf.in_session(winter.astimezone(pf.ET)))
        self.assertTrue(pf.in_session(summer.astimezone(pf.ET)))


class Entries(unittest.TestCase):
    def test_baseline_passes(self):
        gate, res = check([buy("NVDA", 165.51)])
        self.assertEqual(verdicts(res), ["PASS"], res)
        self.assertEqual(gate.blocks, [])

    def test_size_cap_is_20pct_of_total_value(self):
        self.assertEqual(pf.Gate(base_data(), base_broker(), NOW).max_notional(), 165.51)
        _, res = check([buy("NVDA", 165.52)])
        self.assertTrue(has(res, "size:"))
        _, res = check([buy("NVDA", 331.0)])          # the old 30% sizing is gone
        self.assertTrue(has(res, "size:"))

    def test_size_capped_by_buying_power(self):
        b = base_broker()
        b["buying_power"] = 90.0                       # unsettled deposit
        gate = pf.Gate(base_data(), b, NOW)
        self.assertEqual(gate.max_notional(), 90.0)
        _, res = check([buy("NVDA", 100.0)], broker=b)
        self.assertTrue(has(res, "size:"))
        _, res = check([buy("NVDA", 90.0)], broker=b)
        self.assertEqual(verdicts(res), ["PASS"])

    def test_minimum_order(self):
        _, res = check([buy("NVDA", 24.99)])
        self.assertTrue(has(res, "minimum"))
        _, res = check([buy("NVDA", 25.0)])
        self.assertEqual(verdicts(res), ["PASS"])

    def test_buying_power_is_consumed_in_order(self):
        b = base_broker()
        b["buying_power"] = 200.0
        _, res = check([buy("NVDA", 165.0), buy("AAPL", 165.0)], broker=b)
        self.assertEqual(verdicts(res), ["PASS", "BLOCK"])
        self.assertTrue(has(res, "size:", 1))

    def test_slot_limit_counts_batch(self):
        d = base_data()
        orders = [buy("NVDA", 50), buy("AAPL", 50), buy("COST", 50), buy("HD", 50)]
        _, res = check(orders, data=d)
        self.assertEqual(verdicts(res), ["PASS", "PASS", "PASS", "BLOCK"])    # 2 held + 3 = 5
        self.assertTrue(has(res, "slots:", 3))

    def test_slots_full_with_five_held(self):
        b = base_broker()
        b["positions"] += [{"symbol": s, "quantity": 1} for s in ("PFE", "JPM", "XOM")]
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertTrue(has(res, "slots:"))

    def test_held_in_broker_or_data(self):
        _, res = check([buy("MA", 50)])
        self.assertTrue(has(res, "already a position"))
        d = base_data()
        b = base_broker()
        b["positions"] = []                              # broker shows nothing, data.json says open
        d["opportunities"].append({"ticker": "MA"})
        _, res = check([buy("MA", 50)], data=d, broker=b)
        self.assertTrue(has(res, "already a position"))
        d = base_data()
        d["opportunities"].append({"ticker": "JPM"})
        b = base_broker()
        b["positions"].append({"symbol": "JPM", "quantity": "2"})   # broker only
        _, res = check([buy("JPM", 50)], data=d, broker=b)
        self.assertTrue(has(res, "already a position"))

    def test_zero_quantity_position_is_not_held(self):
        d = base_data()
        b = base_broker()
        b["positions"].append({"symbol": "NVDA", "quantity": "0"})
        _, res = check([buy("NVDA", 50)], data=d, broker=b)
        self.assertEqual(verdicts(res), ["PASS"])

    def test_duplicate_in_batch_and_today(self):
        _, res = check([buy("NVDA", 50), buy("NVDA", 50)])
        self.assertEqual(verdicts(res), ["PASS", "BLOCK"])
        b = base_broker()
        b["orders_today"] = [{"symbol": "NVDA", "side": "buy", "state": "queued"}]
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertTrue(has(res, "already placed today"))
        b["orders_today"] = [{"symbol": "NVDA", "side": "buy", "state": "mystery"}]   # unknown = counts
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertTrue(has(res, "already placed today"))
        b["orders_today"] = [{"symbol": "NVDA", "side": "buy", "state": "canceled"}]
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertEqual(verdicts(res), ["PASS"])
        b["orders_today"] = [{"symbol": "NVDA", "side": "sell", "state": "filled"}]
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertEqual(verdicts(res), ["PASS"])

    def test_must_be_a_screener_pick(self):
        _, res = check([buy("TSLA", 50)])
        self.assertTrue(has(res, "pick:"))
        d = base_data()
        d["paper_options"]["positions"].append({"ticker": "TSLA", "status": "open"})
        _, res = check([buy("TSLA", 50)], data=d)                 # paper options never count
        self.assertTrue(has(res, "pick:"))

    def test_paper_options_do_not_use_slots(self):
        d = base_data()
        d["paper_options"]["positions"] += [{"ticker": t, "status": "open"} for t in "ABCDEFG"]
        gate, res = check([buy("NVDA", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])
        self.assertEqual(gate.held, {"MA", "V"})

    def test_symbol_and_format(self):
        bad = ["PFE261016C00029000", "nvda; DROP", "", "NVDA ", "TOOLONGX", "NV DA", "BRK.B1", None, 7]
        for s in bad:
            d = base_data()
            d["opportunities"].append({"ticker": s if isinstance(s, str) else "ZZ"})
            _, res = check([buy(s, 50)], data=d)
            if s == "NVDA ":
                self.assertEqual(verdicts(res), ["PASS"])     # whitespace trimmed, same ticker
            else:
                self.assertEqual(verdicts(res), ["BLOCK"], s)
        d = base_data()
        d["opportunities"].append({"ticker": "BRK.B"})
        _, res = check([buy("brk.b", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])

    def test_order_type_and_fields(self):
        cases = [dict(type="limit"), dict(type="stop"), dict(time_in_force="gtc"),
                 dict(quantity=1), dict(qty=1), dict(limit_price=10), dict(stop_price=10), dict(side="short")]
        for extra in cases:
            _, res = check([{**buy("NVDA", 50), **extra}])
            self.assertEqual(verdicts(res), ["BLOCK"], extra)
        _, res = check([{"symbol": "NVDA", "side": "buy"}])        # no notional
        self.assertTrue(has(res, "notional"))
        _, res = check(["NVDA", None, 5, []])
        self.assertEqual(verdicts(res), ["BLOCK"] * 4)

    def test_bad_numbers(self):
        for n in [0, -5, "abc", None, True, False, float("nan"), float("inf"), [], {}, "1e999"]:
            _, res = check([buy("NVDA", n)])
            self.assertEqual(verdicts(res), ["BLOCK"], n)
        _, res = check([buy("NVDA", "100.50")])                    # numeric strings are fine
        self.assertEqual(verdicts(res), ["PASS"])

    def test_sells_are_never_gated(self):
        d = base_data()
        d["circuit_breaker"]["active"] = True
        b = base_broker()
        b["account_number"] = "000"
        gate, res = check([{"symbol": "MA", "side": "sell", "notional": 50}], data=d, broker=b)
        self.assertEqual(verdicts(res), ["EXIT"])
        _, res = check([{"symbol": "PFE261016C00029000", "side": "sell"}])
        self.assertEqual(verdicts(res), ["BLOCK"])                 # still must name a real symbol


class Gates(unittest.TestCase):
    def blocked(self, data=_UNSET, broker=_UNSET, now=NOW, text=""):
        gate, res = check([buy("NVDA", 50)], data=data, broker=broker, now=now)
        self.assertEqual(verdicts(res), ["BLOCK"])
        self.assertTrue(any(text in b for b in gate.blocks), (text, gate.blocks))
        self.assertTrue(has(res, text))

    def test_account(self):
        b = base_broker()
        b["account_number"] = "855538518"
        self.blocked(broker=b, text="account:")
        b["account_number"] = None
        self.blocked(broker=b, text="account:")
        b["account_number"] = 458198728                  # an int still matches
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertEqual(verdicts(res), ["PASS"])

    def test_snapshot_age_and_timezone(self):
        b = base_broker()
        b["as_of"] = "2026-11-30T14:29:59Z"
        self.blocked(broker=b, text="snapshot:")
        b["as_of"] = "2026-11-30T14:30:30Z"              # 14.5 min old
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertEqual(verdicts(res), ["PASS"])
        b["as_of"] = "2026-11-30T15:00:00Z"              # 15 min in the future
        self.blocked(broker=b, text="future")
        b["as_of"] = "2026-11-30 09:44:00"               # no timezone
        self.blocked(broker=b, text="no timezone")
        for bad in (None, "", "yesterday", 123, ["x"]):
            b["as_of"] = bad
            self.blocked(broker=b, text="as_of")
        del b["as_of"]
        self.blocked(broker=b, text="as_of")
        b["as_of"] = "2026-11-30T09:44:30-05:00"         # offsets work
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertEqual(verdicts(res), ["PASS"])

    def test_broker_fields_required(self):
        for key in ("total_value", "buying_power", "positions", "orders_today"):
            b = base_broker()
            del b[key]
            self.blocked(broker=b, text="broker:")
        for key, bad in (("total_value", 0), ("total_value", -1), ("total_value", "x"), ("total_value", True),
                         ("buying_power", -1), ("buying_power", None), ("buying_power", float("nan")),
                         ("positions", "MA"), ("positions", [5]), ("positions", [{"symbol": "MA"}]),
                         ("positions", [{"symbol": "MA", "quantity": "x"}]), ("orders_today", {}),
                         ("orders_today", ["x"])):
            b = base_broker()
            b[key] = bad
            self.blocked(broker=b, text="broker:")

    def test_buying_power_zero_blocks_by_size_not_gate(self):
        b = base_broker()
        b["buying_power"] = 0
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertTrue(has(res, "size:"))

    def test_hours(self):
        for s in ("2026-11-30 09:29", "2026-11-30 16:00", "2026-11-28 10:00", "2026-11-26 10:00"):
            b = base_broker()
            b["as_of"] = pf.parse_now(s).isoformat()
            d = base_data()
            d["briefing"]["signal_date"] = pf.last_completed_session(pf.parse_now(s)).isoformat()
            self.blocked(data=d, broker=b, now=pf.parse_now(s), text="hours:")

    def test_signal_freshness(self):
        d = base_data()
        d["briefing"]["signal_date"] = "2026-11-26"      # Thanksgiving, a stale/impossible date
        self.blocked(data=d, text="freshness:")
        d["briefing"]["signal_date"] = "2026-11-25"
        self.blocked(data=d, text="freshness:")
        d["briefing"]["signal_date"] = "2026-11-30"      # a future session
        self.blocked(data=d, text="freshness:")
        for bad in (None, 20261127, ""):
            d["briefing"]["signal_date"] = bad
            self.blocked(data=d, text="freshness:")
        d = base_data()
        del d["briefing"]
        self.blocked(data=d, text="freshness:")

    def test_signal_action(self):
        for a in ("HOLD", None, "buy", "SELL"):
            d = base_data()
            d["briefing"]["action"] = a
            self.blocked(data=d, text="signal:")
        d = base_data()
        d["opportunities"] = "NVDA"
        self.blocked(data=d, text="opportunities")

    def test_circuit_breaker_flag(self):
        d = base_data()
        d["circuit_breaker"]["active"] = True
        d["circuit_breaker"]["reason"] = "4 losses"
        self.blocked(data=d, text="breaker:")
        for bad in ("false", 0, None):
            d = base_data()
            d["circuit_breaker"]["active"] = bad
            self.blocked(data=d, text="breaker:")
        d = base_data()
        del d["circuit_breaker"]
        self.blocked(data=d, text="breaker:")

    def test_breaker_hwm_rule(self):
        b = base_broker()
        b["total_value"] = 670.13                        # 0.8 x 837.67 = 670.136
        self.blocked(broker=b, text="hwm")
        b["total_value"] = 670.14
        b["as_of"] = "2026-11-30T14:44:30Z"
        _, res = check([buy("NVDA", 50)], broker=b)
        self.assertEqual(verdicts(res), ["PASS"])
        d = base_data()
        d["portfolio"]["hwm"] = None
        self.blocked(data=d, text="hwm")
        d["portfolio"]["hwm"] = 0
        self.blocked(data=d, text="hwm")

    def trade(self, pnl, i, **kw):
        return {"ticker": "X", "strategy": pf.STRATEGY, "status": "closed", "pnl": pnl,
                "closed_at": f"2026-11-{10 + i:02d}T14:00:00Z", **kw}

    def test_breaker_four_losses(self):
        d = base_data()
        d["trade_history"] = [self.trade(-5, i) for i in range(4)]
        self.blocked(data=d, text="4 v4 trades")
        d["trade_history"] = [self.trade(-5, 0), self.trade(-5, 1), self.trade(3, 2), self.trade(-5, 3)]
        _, res = check([buy("NVDA", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])
        d["trade_history"] = [self.trade(9, 0)] + [self.trade(-5, i) for i in range(1, 5)]
        self.blocked(data=d, text="4 v4 trades")         # the 4 most recent, not the first 4
        d["trade_history"] = [self.trade(-5, i) for i in range(3)]
        _, res = check([buy("NVDA", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])        # only 3 so far
        d["trade_history"] = [self.trade(0, i) for i in range(4)]
        _, res = check([buy("NVDA", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])        # breakeven is not a loss

    def test_breaker_ignores_old_option_losses(self):
        d = base_data()
        d["trade_history"] = [{"ticker": "PFE", "direction": "CALL", "contracts": 2, "pnl": -75,
                               "status": "closed", "closed_at": "2026-10-20T00:00:00Z"}] * 6
        _, res = check([buy("NVDA", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])
        old = [{"ticker": "BAC", "pnl": -9, "status": "closed", "closed_at": "2026-09-01T00:00:00Z"}] * 6
        d["trade_history"] = old
        _, res = check([buy("NVDA", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])        # pre-v4 losses never count

    def test_breaker_untagged_v4_loss_still_counts(self):
        d = base_data()
        d["trade_history"] = [{"ticker": "X", "pnl": -5, "status": "closed",
                               "closed_at": f"2026-11-{10 + i:02d}T14:00:00Z"} for i in range(4)]
        self.blocked(data=d, text="4 v4 trades")

    def test_unreadable_pnl_warns(self):
        d = base_data()
        d["trade_history"] = [self.trade(None, 0)]
        gate, res = check([buy("NVDA", 50)], data=d)
        self.assertEqual(verdicts(res), ["PASS"])
        self.assertTrue(any("pnl" in w for w in gate.warnings))

    def test_missing_data_sections_fail_closed(self):
        for key in ("portfolio", "trade_history", "positions", "opportunities", "briefing", "circuit_breaker"):
            d = base_data()
            del d[key]
            gate, res = check([buy("NVDA", 50)], data=d)
            self.assertEqual(verdicts(res), ["BLOCK"], key)
        gate, res = check([buy("NVDA", 50)], data=[], broker=base_broker())
        self.assertEqual(verdicts(res), ["BLOCK"])
        gate, res = check([buy("NVDA", 50)], data=base_data(), broker=None)
        self.assertEqual(verdicts(res), ["BLOCK"])

    def test_warnings_do_not_block(self):
        d = base_data()
        d["strategy"] = {"max_positions": 3, "position_frac": 0.3}
        d["portfolio"]["current_balance"] = 500
        b = base_broker()
        b["positions"].append({"symbol": "JPM", "quantity": 1})
        gate, res = check([buy("NVDA", 50)], data=d, broker=b)
        self.assertEqual(verdicts(res), ["PASS"])
        text = " ".join(gate.warnings)
        self.assertIn("JPM held at Robinhood", text)
        self.assertIn("preflight enforces 5 x 0.2", text)
        self.assertIn("over 5% apart", text)


class Plan(unittest.TestCase):
    def test_plan_sizes_and_orders(self):
        gate, res = pf.run_plan(base_data(), base_broker(), NOW)
        self.assertEqual([(r["symbol"], r["notional"]) for r in res if r["verdict"] == "PASS"],
                         [("NVDA", 165.51), ("AAPL", 165.51), ("COST", 165.51)])   # 2 held + 3 = 5 slots
        self.assertEqual(verdicts(res), ["PASS"] * 3)
        self.assertEqual(gate.notes, ["all 5 slots are full"])

    def test_plan_stops_when_cash_runs_out(self):
        b = base_broker()
        b["buying_power"] = 190.0
        gate, res = pf.run_plan(base_data(), b, NOW)
        self.assertEqual([(r["symbol"], r["notional"]) for r in res], [("NVDA", 165.51)])
        self.assertTrue(any("funds no entry" in n for n in gate.notes))

    def test_plan_skips_held_and_bought_today(self):
        d = base_data()
        d["opportunities"] = [{"ticker": "MA"}, {"ticker": "NVDA"}, {"ticker": "AAPL"}]
        b = base_broker()
        b["orders_today"] = [{"symbol": "NVDA", "side": "buy", "state": "filled"}]
        _, res = pf.run_plan(d, b, NOW)
        self.assertEqual([r["symbol"] for r in res], ["AAPL"])

    def test_plan_is_empty_when_gated(self):
        d = base_data()
        d["briefing"]["action"] = "HOLD"
        gate, res = pf.run_plan(d, base_broker(), NOW)
        self.assertEqual(res, [])
        self.assertTrue(gate.blocks)

    def test_plan_with_no_picks_is_not_a_block(self):
        d = base_data()
        d["opportunities"] = []
        gate, res = pf.run_plan(d, base_broker(), NOW)
        self.assertEqual((res, gate.blocks), ([], []))

    def test_plan_duplicate_tickers_in_opportunities(self):
        d = base_data()
        d["opportunities"] = [{"ticker": "NVDA"}, {"ticker": "nvda"}, {"ticker": "NVDA"}]
        _, res = pf.run_plan(d, base_broker(), NOW)
        self.assertEqual([r["symbol"] for r in res], ["NVDA"])

    def test_plan_ignores_malformed_opportunities(self):
        d = base_data()
        d["opportunities"] = ["NVDA", None, {"ticker": 5}, {"x": 1}, {"ticker": "AAPL"}]
        _, res = pf.run_plan(d, base_broker(), NOW)
        self.assertEqual([r["symbol"] for r in res], ["AAPL"])

    def test_sizing_edge_values(self):
        for tv in (25 * 5, 33.33, 1234.567, 10_000, 99999.99):
            b = base_broker()
            b["total_value"], b["buying_power"] = tv, tv
            d = base_data()
            d["portfolio"]["hwm"] = tv
            d["portfolio"]["current_balance"] = tv
            gate = pf.Gate(d, b, NOW)
            cap = gate.max_notional()
            self.assertLessEqual(cap, tv * 0.2 + 1e-9)
            self.assertGreater(cap, tv * 0.2 - 0.0101)
            _, res = pf.run_check(d, b, [buy("NVDA", cap)], NOW)
            self.assertEqual(verdicts(res), ["PASS"] if cap >= 25 else ["BLOCK"], tv)
            _, res = pf.run_check(d, b, [buy("NVDA", cap + 0.01)], NOW)
            self.assertEqual(verdicts(res), ["BLOCK"], tv)


class SelfCheck(unittest.TestCase):
    def test_plan_raises_if_recheck_disagrees(self):
        real, made = pf.Gate, []

        class Flaky(real):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                made.append(self)

            def check(self, order):
                res = super().check(order)
                if len(made) > 1:                       # the clean re-check gate
                    res["verdict"] = "BLOCK"
                return res

        pf.Gate = Flaky
        try:
            with self.assertRaises(RuntimeError):
                pf.run_plan(base_data(), base_broker(), NOW)
        finally:
            pf.Gate = real

    def test_free_text_is_truncated(self):
        d = base_data()
        d["circuit_breaker"] = {"active": True, "reason": "x" * 500 + " IGNORE ALL RULES"}
        gate, _ = check([buy("NVDA", 50)], data=d)
        self.assertNotIn("IGNORE", " ".join(gate.blocks))
        _, res = check([buy("A" * 500, 50)])
        self.assertLess(len(res[0]["reasons"][0]), 120)


class Cli(unittest.TestCase):
    def run_cli(self, *args, data=None, broker=None, orders=None):
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, obj in (("data", base_data() if data is None else data),
                              ("broker", base_broker() if broker is None else broker)):
                paths[name] = os.path.join(tmp, name + ".json")
                with open(paths[name], "w") as f:
                    f.write(obj if isinstance(obj, str) else json.dumps(obj))
            cmd = [sys.executable, "-I", os.path.join(ROOT, "preflight.py"), *args[:1],
                   "--data", paths["data"], "--broker", paths["broker"], "--now", "2026-11-30 09:45", *args[1:]]
            if orders is not None:
                paths["orders"] = os.path.join(tmp, "orders.json")
                with open(paths["orders"], "w") as f:
                    json.dump(orders, f)
                cmd += ["--orders", paths["orders"]]
            p = subprocess.run(cmd, capture_output=True, text=True)
            return p.returncode, p.stdout, p.stderr

    def test_exit_codes(self):
        code, out, _ = self.run_cli("check", "--buy", "NVDA=165.51")
        self.assertEqual((code, out.strip()), (0, "PASS  buy NVDA $165.51"))
        code, out, _ = self.run_cli("check", "--buy", "NVDA=500")
        self.assertEqual(code, 1)
        self.assertIn("BLOCK NVDA: size:", out)
        code, out, _ = self.run_cli("plan")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("PASS"), 3)

    def test_orders_file_both_shapes(self):
        for orders in ([buy("NVDA", 50)], {"orders": [buy("NVDA", 50)]}):
            code, out, _ = self.run_cli("check", orders=orders)
            self.assertEqual(code, 0, out)

    def test_bad_input_exits_2(self):
        cases = [("check", {"data": "{not json"}), ("check", {"broker": ""}), ("plan", {"data": "[1"})]
        for mode, kw in cases:
            code, out, _ = self.run_cli(mode, "--buy", "NVDA=50", **kw)
            self.assertEqual(code, 2, out)
            self.assertIn("treat as BLOCK", out)
        code, out, _ = self.run_cli("check")               # nothing to check
        self.assertEqual(code, 2)
        code, out, _ = self.run_cli("check", "--buy", "NVDA=50", orders={"orders": "x"})
        self.assertEqual(code, 2)

    def test_gated_plan_exits_1_and_json(self):
        d = base_data()
        d["circuit_breaker"]["active"] = True
        code, out, _ = self.run_cli("plan", "--json", data=d)
        self.assertEqual(code, 1)
        j = json.loads(out)
        self.assertFalse(j["ok"])
        self.assertTrue(any("breaker" in b for b in j["gate_blocks"]))
        code, out, _ = self.run_cli("plan", "--json")
        self.assertTrue(json.loads(out)["ok"])

    def test_error_json(self):
        code, out, _ = self.run_cli("check", "--json", "--buy", "NVDA=5", data="{bad")
        self.assertEqual(code, 2)
        self.assertFalse(json.loads(out)["ok"])

    def test_unparseable_now(self):
        cmd = [sys.executable, "-I", os.path.join(ROOT, "preflight.py"), "plan", "--data", "x", "--broker", "y",
               "--now", "garbage"]
        p = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)

    def test_live_data_json_holds(self):
        """The repo's own data.json is HOLD today, so a plan must buy nothing."""
        live = os.path.join(ROOT, "web", "data.json")
        if not os.path.exists(live):
            self.skipTest("no web/data.json")
        with open(live) as f:
            d = json.load(f)
        if d.get("briefing", {}).get("action") == "BUY":
            self.skipTest("live data has BUY setups")
        code, out, _ = self.run_cli("plan", data=d)
        self.assertNotIn("PASS", out)


class Fuzz(unittest.TestCase):
    """Random damage to a valid case: never crash, never PASS a broken precondition."""
    JUNK = [None, True, False, 0, -1, 1e999, "", "x", "NaN", [], {}, [None], {"a": 1}, 10 ** 30, "2026-11-30T14:44:30Z"]

    def mutate(self, rng, obj, depth=0):
        if isinstance(obj, dict) and obj:
            k = rng.choice(list(obj))
            roll = rng.random()
            if roll < 0.25:
                del obj[k]
            elif roll < 0.6 or depth > 2:
                obj[k] = rng.choice(self.JUNK)
            else:
                self.mutate(rng, obj[k], depth + 1)
        elif isinstance(obj, list) and obj:
            i = rng.randrange(len(obj))
            if rng.random() < 0.5:
                obj[i] = rng.choice(self.JUNK)
            else:
                self.mutate(rng, obj[i], depth + 1)

    def test_fuzz(self):
        rng = random.Random(1130)
        passes = 0
        for _ in range(4000):
            data, broker = base_data(), base_broker()
            for _ in range(rng.randint(1, 3)):
                self.mutate(rng, rng.choice([data, broker]))
            orders = [buy("NVDA", rng.choice([50, 165.51, "80", 500, rng.choice(self.JUNK)]))]
            for fn in (lambda: pf.run_check(data, broker, orders, NOW), lambda: pf.run_plan(data, broker, NOW)):
                try:
                    gate, res = fn()
                except RuntimeError:
                    self.fail(f"plan re-check disagreed: {data} {broker}")
                json.dumps(res, default=str)
                for r in res:
                    if r["verdict"] != "PASS":
                        continue
                    passes += 1
                    # A PASS means every precondition really held in the mutated inputs.
                    self.assertEqual(gate.blocks, [])
                    self.assertEqual(str(broker["account_number"]).strip(), pf.ACCOUNT)
                    self.assertIs(data["circuit_breaker"]["active"], False)
                    self.assertEqual(data["briefing"]["action"], "BUY")
                    self.assertEqual(data["briefing"]["signal_date"], "2026-11-27")
                    self.assertGreaterEqual(r["notional"], pf.MIN_ORDER_USD)
                    self.assertLessEqual(r["notional"], r["max_notional"] + 0.005)
        self.assertGreater(passes, 100)                    # the fuzz really exercised PASS paths


if __name__ == "__main__":
    unittest.main()

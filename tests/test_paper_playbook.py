"""Offline tests for paper_playbook.evaluate / summarize.   python3 -m unittest discover -s tests -v"""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import paper_playbook as pp
except ImportError:                      # yfinance/pandas not installed: skip, like the numpy tests
    pp = None

POS = {"ticker": "WMB", "strike": 75.0, "expiry": "2027-01-15", "entry": 1.75}


@unittest.skipIf(pp is None, "yfinance not installed")
class Evaluate(unittest.TestCase):
    def test_holds_between_the_bands(self):
        self.assertEqual(pp.evaluate(POS, date(2026, 12, 20), 2.00, 74.0), (None, None))

    def test_take_profit_at_plus_80_pct(self):
        self.assertEqual(pp.evaluate(POS, date(2026, 12, 20), 3.15, 78.0), ("take profit +80%", 3.15))

    def test_stop_at_minus_50_pct(self):
        self.assertEqual(pp.evaluate(POS, date(2026, 12, 20), 0.87, 71.0), ("stop -50%", 0.87))

    def test_no_quote_stays_open_before_expiry(self):
        self.assertEqual(pp.evaluate(POS, date(2026, 12, 20), None, 71.0), (None, None))
        self.assertEqual(pp.evaluate(POS, date(2026, 12, 20), 0.0, 71.0), (None, None))

    def test_expiry_settles_at_intrinsic(self):
        self.assertEqual(pp.evaluate(POS, date(2027, 1, 15), None, 77.5), ("expired", 2.5))
        self.assertEqual(pp.evaluate(POS, date(2027, 1, 15), None, 72.0), ("expired", 0.0))
        self.assertEqual(pp.evaluate(POS, date(2027, 1, 15), None, None), (None, None))

    def test_summary_compares_option_to_stock(self):
        closed = [
            {"pnl": 100.0, "entry": 1.0, "exit": 2.0, "stock_ret_pct": 5.0},
            {"pnl": -100.0, "entry": 1.0, "exit": 0.0, "stock_ret_pct": 1.0},
        ]
        s = pp.summarize(closed)
        self.assertEqual((s["trades"], s["wins"], s["total_pnl"]), (2, 1, 0.0))
        self.assertEqual((s["avg_ret_pct"], s["avg_stock_ret_pct"]), (0.0, 3.0))
        self.assertIsNone(pp.summarize([])["avg_ret_pct"])


if __name__ == "__main__":
    unittest.main()

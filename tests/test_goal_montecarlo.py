"""Offline tests for research/goal_montecarlo.py (pure maths, synthetic returns; needs numpy)."""
import os
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "research"))
try:
    import numpy as np
    import goal_montecarlo as mc
except ImportError:                      # numpy not installed: the preflight tests still run
    np = None


@unittest.skipIf(np is None, "numpy not installed")
class MonteCarlo(unittest.TestCase):
    def test_trading_days_and_deposit_days(self):
        days = mc.trading_days(date(2026, 11, 30), date(2026, 12, 31))
        self.assertEqual(len(days), 22)                       # 23 weekdays minus Christmas
        self.assertEqual(days[0], date(2026, 12, 1))
        self.assertNotIn(date(2026, 12, 25), days)
        days = mc.trading_days(date(2026, 11, 30), date(2027, 3, 31))
        idx = mc.deposit_days(days, date(2026, 12, 1))
        self.assertEqual([days[i] for i in idx],
                         [date(2026, 12, 1), date(2027, 1, 4), date(2027, 2, 1), date(2027, 3, 1)])
        self.assertEqual(len(mc.deposit_days(days, date(2027, 2, 1))), 2)   # starts at the given month

    def test_wealth_paths(self):
        R = np.zeros((3, 10))
        W = mc.wealth_paths(R, 100.0, 50.0, [0, 5])
        self.assertTrue(np.allclose(W[:, 0], 150) and np.allclose(W[:, -1], 200))
        R = np.full((1, 3), 0.10)                              # deposit lands AFTER that day's return
        W = mc.wealth_paths(R, 100.0, 50.0, [0])
        self.assertAlmostEqual(W[0, 0], 100 * 1.1 + 50)
        self.assertAlmostEqual(W[0, 2], (100 * 1.1 + 50) * 1.21)

    def test_required_deposit_is_exact_and_clamped(self):
        rng = np.random.default_rng(3)
        R = rng.normal(0.0005, 0.01, (200, 120))
        idx = [0, 21, 42, 63, 84, 105]
        d = mc.required_deposit(R, 800.0, idx, 10_000.0, 119)
        for i in (0, 7, 100):
            w = mc.wealth_paths(R[i:i + 1], 800.0, d[i], idx)[0, 119]
            self.assertAlmostEqual(w, 10_000.0, places=4)
        self.assertTrue((mc.required_deposit(R, 800.0, idx, 100.0, 119) == 0).all())   # already past it

    def test_bootstrap(self):
        rets = np.arange(1000, dtype=float)
        a = mc.stationary_bootstrap(rets, 50, 400, 20, np.random.default_rng(1))
        b = mc.stationary_bootstrap(rets, 50, 400, 20, np.random.default_rng(1))
        self.assertTrue((a == b).all())                       # same seed, same paths
        self.assertEqual(a.shape, (400, 50))
        self.assertTrue(set(np.unique(a)) <= set(rets))
        step = (np.diff(a, axis=1) == 1) | (np.diff(a, axis=1) == -999)
        self.assertAlmostEqual(step.mean(), 1 - 1 / 20, delta=0.02)   # mean block length ~20
        one = mc.stationary_bootstrap(rets, 50, 5, 1, np.random.default_rng(2))
        self.assertGreater(len(np.unique(one)), 40)           # block 1 = plain iid resampling

    def test_required_constant_return(self):
        idx = [0, 21, 42]
        r = mc.required_constant_return(1000.0, 0.0, idx, 252, 2000.0)
        self.assertAlmostEqual(r, 1.0, places=3)              # doubling in a year
        r0 = mc.required_constant_return(1000.0, 500.0, idx, 63, 1000.0 + 500 * 3)
        self.assertLess(abs(r0), 0.01)                        # deposits alone already get there

    def test_window_returns_and_drawdown(self):
        w = mc.window_returns(np.array([0.1, -0.1, 0.1, 0.1]), 2)
        self.assertTrue(np.allclose(w, [-0.01, -0.01, 0.21]))
        self.assertAlmostEqual(mc.max_drawdown(np.array([0.5, -0.5, 0.1])), 0.5)


if __name__ == "__main__":
    unittest.main()

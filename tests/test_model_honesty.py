"""Tests for the uncertainty ranges on the trend, heat cost and pace planner (made-up numbers)."""
import unittest

import numpy as np
import pandas as pd

from tests.test_tcx import load_app_functions


class ModelHonestyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app_functions()

    def test_trend_needs_enough_runs(self):
        r = self.app["trend_change"]([6.0, 6.1], [5.9, 5.8, 5.9])
        self.assertEqual(r["verdict"], "not enough data")

    def test_trend_small_change_in_noisy_runs_is_not_called(self):
        earlier = [6.00, 6.30, 5.80, 6.20, 5.90]   # noisy: about 15 s/km scatter
        recent = [6.02, 6.25, 5.85]
        r = self.app["trend_change"](earlier, recent)
        self.assertEqual(r["verdict"], "no clear change")
        self.assertLess(r["low_sec"], 0)
        self.assertGreater(r["high_sec"], 0)

    def test_trend_clear_gain_is_called_faster(self):
        earlier = [6.00, 6.02, 5.98, 6.01, 5.99]
        recent = [5.80, 5.81, 5.79]
        r = self.app["trend_change"](earlier, recent)
        self.assertEqual(r["verdict"], "faster")
        self.assertAlmostEqual(r["diff_sec"], 12.0, delta=1.0)
        self.assertGreater(r["low_sec"], 0)

    def test_trend_clear_loss_is_called_slower(self):
        r = self.app["trend_change"]([5.80, 5.81, 5.79, 5.80], [6.00, 6.02, 5.98])
        self.assertEqual(r["verdict"], "slower")
        self.assertLess(r["diff_sec"], 0)

    def _runs(self, dews, noise):
        rng = np.random.default_rng(1)
        a = {f"r{i}": {"a": 40 + 1.0 * d + rng.normal(0, noise), "n": 30,
                       "time": f"2026-11-{i + 1:02d}T00:00:00+00:00"} for i, d in enumerate(dews)}
        meta = {f"r{i}": {"weather": {"dew_c": d}} for i, d in enumerate(dews)}
        return {"run_intercepts": a}, meta

    def test_heat_cost_reports_range_and_strong_evidence(self):
        model, meta = self._runs([20, 21, 22, 23, 24, 25, 26, 27], noise=0.3)
        hm = self.app["fit_heat_model"](model, meta, 21.0)
        self.assertAlmostEqual(hm["raw_slope"], 1.0, delta=0.2)
        self.assertLess(hm["p"], 0.01)
        self.assertLess(hm["lo90"], hm["raw_slope"])
        self.assertGreater(hm["hi90"], hm["raw_slope"])

    def test_heat_cost_is_weak_when_runs_are_noisy(self):
        model, meta = self._runs([21, 25, 22, 26, 23, 27, 24], noise=6.0)
        hm = self.app["fit_heat_model"](model, meta, 21.0)
        self.assertGreater(hm["p"], 0.1)
        self.assertLess(hm["lo90"], 0)

    def test_pace_window_widens_far_from_the_data(self):
        model = {"order": 1, "coeffs": np.array([10.0, 50.0]), "s_err": 5.0, "n": 100, "x_mean": 10.0,
                 "sxx": 50.0, "t_crit": 1.0, "iso_v": None}
        mid_n, lo_n, hi_n = self.app["predict_speed_from_hr"](model, 150)   # 10 km/h, at the centre
        mid_f, lo_f, hi_f = self.app["predict_speed_from_hr"](model, 190)   # 14 km/h, far away
        self.assertGreater(hi_f - lo_f, hi_n - lo_n)
        self.assertAlmostEqual(mid_n, 10.0)


if __name__ == "__main__":
    unittest.main()


class DriftReadingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app_functions()

    def test_readings(self):
        read = self.app["drift_reading"]
        self.assertIn("well matched", read(1.0))
        self.assertIn("Normal", read(4.0))
        self.assertIn("Above 5%", read(7.0))
        self.assertIn("Large", read(15.0))
        self.assertIn("varied a lot", read(2.0, 0.3))

    def test_speed_spread(self):
        n = 900
        t = pd.date_range("2026-12-01", periods=n, freq="s", tz="UTC")
        steady = pd.DataFrame({"time": t, "speed_ms": 3.0})
        surging = pd.DataFrame({"time": t, "speed_ms": np.where((np.arange(n) // 60) % 2, 4.5, 2.5)})
        self.assertLess(self.app["running_speed_cv"](steady), 0.01)
        self.assertGreater(self.app["running_speed_cv"](surging), 0.2)

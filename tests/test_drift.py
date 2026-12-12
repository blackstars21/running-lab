"""Tests for heart-rate drift, using a made-up steady run you can check by hand."""
import unittest

import pandas as pd

from tests.test_tcx import load_app_functions


def steady_run(minutes_after_warmup):
    """One reading per second at 3 m/s: 5 min warm-up, then HR 152 for half and 160 for half."""
    half = minutes_after_warmup * 30
    hr = [100] * 300 + [152] * half + [160] * half
    time = pd.date_range("2026-12-01T10:00:00Z", periods=len(hr), freq="1s")
    return pd.DataFrame({"time": time, "hr": hr, "speed_ms": 3.0})


class DriftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drift = staticmethod(load_app_functions()["heart_rate_drift"])

    def test_hand_checked_drift(self):
        self.assertAlmostEqual(self.drift(steady_run(20)), 5.0)  # 1 - 152/160 = 5%

    def test_short_run_gives_no_number(self):
        self.assertIsNone(self.drift(steady_run(14)))


if __name__ == "__main__":
    unittest.main()

"""Tests for cadence fade, using a made-up run you can check by hand."""
import unittest

import pandas as pd

from tests.test_tcx import load_app_functions


def make_run(minutes_after_warmup):
    """One reading per second: 5 min warm-up, then 170 steps at 3.0 m/s, then 165 steps at 2.7 m/s."""
    half = minutes_after_warmup * 30
    cadence = [150] * 300 + [170] * half + [165] * half
    speed = [2.0] * 300 + [3.0] * half + [2.7] * half
    time = pd.date_range("2026-12-01T10:00:00Z", periods=len(cadence), freq="1s")
    return pd.DataFrame({"time": time, "cadence_spm": cadence, "speed_ms": speed})


class CadenceFadeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fade = staticmethod(load_app_functions()["cadence_fade"])

    def test_hand_checked_fade(self):
        result = self.fade(make_run(20))
        self.assertAlmostEqual(result["fade_spm"], 5.0)            # 170 - 165
        self.assertAlmostEqual(result["speed_change_pct"], -10.0)  # 3.0 -> 2.7 m/s

    def test_readings_below_140_are_left_out(self):
        df = make_run(21)
        df.loc[400:459, "cadence_spm"] = 120    # one minute of walking in the first half
        df.loc[1200:1259, "cadence_spm"] = 120  # and one in the second
        self.assertAlmostEqual(self.fade(df)["fade_spm"], 5.0, delta=0.1)

    def test_short_run_gives_no_number(self):
        self.assertIsNone(self.fade(make_run(14)))

    def test_first_third_against_last_third(self):
        thirds = load_app_functions()["cadence_thirds"]
        run = make_run(21)  # 630 s at 170, then 630 s at 165: each outer third is purely one of them
        result = thirds(run)
        self.assertAlmostEqual(result["first_spm"], 170.0)
        self.assertAlmostEqual(result["last_spm"], 165.0)
        self.assertAlmostEqual(result["speed_change_pct"], -10.0)

    def test_long_run_is_the_longest_of_each_week(self):
        pick = load_app_functions()["long_runs"]
        runs = [{"start_time_utc": f"2026-{d}T10:00:00+00:00", "distance_m": m}
                for d, m in (("11-30", 3000), ("12-06", 8000), ("12-08", 5000))]
        self.assertEqual([r["distance_m"] for r in pick(runs)], [8000, 5000])


if __name__ == "__main__":
    unittest.main()

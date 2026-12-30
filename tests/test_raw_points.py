"""The "Raw points" choice under Advanced settings, on a made-up treadmill-free run."""
import unittest

import numpy as np
import pandas as pd

from test_tcx import load_app_functions


class RawPointsTest(unittest.TestCase):
    def test_one_second_bins_keep_one_heart_rate_per_reading(self):
        app = load_app_functions()
        t = np.arange(600.0)
        run = pd.DataFrame({
            "run_id": "made-up", "run_date": "2026-12-01",
            "time": pd.date_range("2026-12-01T10:00:00Z", periods=len(t), freq="1s"),
            "elapsed_sec": t, "distance_m": t * 3.0, "speed_ms": 3.0,
            "hr": 130 + t // 30, "cadence_spm": 170.0, "lat": 1.3, "lon": 103.8, "altitude_m": 10.0,
        })
        settings = {"cutoff_pace_sec": 390, "fastest_pace_sec": 150, "hr_lag_sec": 25, "bin_sec": 1,
                    "filter_dropouts": True, "min_cadence_spm": 140, "exclude_hills": True}

        out = app["process_run"](run, settings)

        # 600 readings, less the first 90 s and the last 25 s (no later heart rate to line up with)
        self.assertEqual(len(out), 485)
        self.assertEqual(list(out.columns).count("hr"), 1)
        # heart rate is the one from 25 s later: at 90 s that is 130 + 115 // 30
        self.assertEqual(out["hr"].iloc[0], 133)


if __name__ == "__main__":
    unittest.main()

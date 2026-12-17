"""The Coach's fitness-trend sentence must never crash, whatever amount of (made-up) data there is."""
import unittest

import pandas as pd

from tests.test_tcx import load_app_functions

app = load_app_functions()


def ctx(n_runs):
    zones = [{"mid_bpm": 120}, {"mid_bpm": 145}, {}, {"lo_bpm": 170}]
    model = {"coeffs": [10.0, 40.0],
             "run_intercepts": {f"r{i}": {"n": 20, "a": 38.0 + i * 0.3, "hr_mean": 145,
                                          "time": pd.Timestamp("2026-10-01", tz="UTC") + pd.Timedelta(days=i)}
                                for i in range(n_runs)}}
    app["model_for_env"] = lambda *a, **k: (model if n_runs else None, None)
    app["fit_heat_model"] = lambda *a, **k: None
    return {"settings": {"half_life_days": 21}, "clean_all": None, "zones": zones, "meta_by_id": {}}


class FitnessTrendTest(unittest.TestCase):
    def test_any_amount_of_data_gives_a_sentence_or_nothing(self):
        for n in (0, 5, 6, 12):
            line = app["fitness_trend_line"](ctx(n))
            self.assertTrue(line is None or line.startswith("Fitness trend:"), (n, line))

    def test_no_runs_says_nothing(self):
        self.assertIsNone(app["fitness_trend_line"](ctx(0)))


if __name__ == "__main__":
    unittest.main()

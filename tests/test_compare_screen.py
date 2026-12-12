"""Tests for the Compare screen itself, using made-up runs and lifts."""
import unittest

from streamlit.testing.v1 import AppTest


def screen():
    import pandas as pd
    from tests.test_tcx import load_app_functions

    app = load_app_functions()
    monday = pd.Timestamp.now(tz="UTC").normalize()
    monday -= pd.Timedelta(days=monday.weekday())
    # 20 km every week, then nothing in the last 4 finished weeks
    runs = [{"start_time_utc": (monday - pd.Timedelta(weeks=w)).isoformat(), "distance_m": 20000.0,
             "duration_sec": 7200.0, "sport": "running"} for w in range(5, 17)]
    sets = pd.DataFrame([{"exercise_title": "Squat (Barbell)", "start_time": pd.Timestamp("2024-01-01") + pd.Timedelta(weeks=i),
                          "weight_kg": 60.0 + i % 3, "reps": 5, "set_type": "normal", "set_index": 0}
                         for i in range(20)])
    app["render_compare"](runs, sets)


class CompareScreenTest(unittest.TestCase):
    def setUp(self):
        self.at = AppTest.from_function(screen, default_timeout=120).run()

    def verdict(self):
        return next(m.value for m in self.at.markdown if 'class="insight"' in m.value and "Block" in m.value)

    def choose(self, measure):
        self.at.selectbox[0].set_value(measure).run()
        self.assertFalse(self.at.exception)

    def test_weeks_off_since_the_latest_run_count_as_zero(self):
        self.assertIn("10.0 km less per week", self.verdict())

    def test_long_run_leaves_weeks_without_a_run_out_and_says_so(self):
        self.choose("Long run distance")
        self.assertIn("per long run", self.verdict())
        self.assertIn("4 in block B", " ".join(c.value for c in self.at.caption))

    def test_switching_measure_moves_the_dates(self):
        before = [d.value for d in self.at.date_input]
        self.choose("Estimated 1RM: Squat (Barbell)")
        self.assertNotEqual([d.value for d in self.at.date_input], before)
        self.assertNotIn("Not enough data", self.verdict())


if __name__ == "__main__":
    unittest.main()

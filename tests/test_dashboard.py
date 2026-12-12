"""Tests for the dashboard's lifting summary, using made-up sets."""
import unittest

import pandas as pd

from tests.test_tcx import load_app_functions


class LiftSessionsTest(unittest.TestCase):
    def test_one_row_per_workout_without_warmups(self):
        summarise = load_app_functions()["lift_sessions"]
        sets = pd.DataFrame([
            ("2026-12-01", "Squat", 0, "warmup", 100, 3),
            ("2026-12-01", "Squat", 1, "normal", 60, 10),   # estimate 80
            ("2026-12-01", "Squat", 2, "normal", 70, 3),    # estimate 77, heaviest
            ("2026-12-08", "Squat", 0, "normal", 90, 1),    # single rep: 90
            ("2026-12-08", "Other", 0, "normal", 200, 5),
        ], columns=["start_time", "exercise_title", "set_index", "set_type", "weight_kg", "reps"])

        table = summarise(sets, "Squat")
        self.assertEqual(list(table["sets"]), [2, 1])
        self.assertEqual(list(table["top_weight"]), [70, 90])
        self.assertEqual(list(table["est_1rm"].round(1)), [80.0, 90.0])

    def test_muscle_strength_combines_exercises_of_different_weights(self):
        index = load_app_functions()["muscle_strength_index"]
        rows = []
        for month, factor in ((10, 0.9), (11, 1.0), (12, 1.1)):  # each lift: 90%, 100%, 110% of usual
            for name, weight in (("Squat (Barbell)", 100), ("Leg Extension (Machine)", 40)):
                rows.append((pd.Timestamp(2026, month, 1), name, 0, "normal", weight * factor, 1))
        sets = pd.DataFrame(rows, columns=["start_time", "exercise_title", "set_index", "set_type", "weight_kg", "reps"])

        table = index(sets, "Quads")
        self.assertEqual(list(table["month"]), ["2026-10", "2026-11", "2026-12"])
        self.assertEqual(list(table["score"].round(1)), [90.0, 100.0, 110.0])
        self.assertEqual(list(table["exercises"]), [2, 2, 2])

    def test_combining_runs_does_not_count_one_twice(self):
        combine = load_app_functions()["combine_runs"]

        def run(start, file_hash):
            return {"start_time_utc": start, "duration_sec": 1800, "file_hash": file_hash}

        both = combine([run("2026-12-01T10:00:00+00:00", "a")],
                       [run("2026-12-01T10:00:30+00:00", "b"), run("2026-11-27T10:00:00+00:00", "c")])
        self.assertEqual([m["file_hash"] for m in both], ["c", "a"])

    def test_flags_big_jumps_and_odd_runs(self):
        app = load_app_functions()
        sets = pd.DataFrame([(pd.Timestamp(2026, 12, d), "Squat (Barbell)", 0, "normal", kg, 1)
                             for d, kg in ((1, 100), (3, 110), (5, 60))],
                            columns=["start_time", "exercise_title", "set_index", "set_type", "weight_kg", "reps"])
        self.assertEqual(app["lift_jumps"](sets)["after"].tolist(), [60])   # 110 -> 60; 100 -> 110 is normal

        runs = [{"distance_m": 5000, "duration_sec": 1800, "avg_hr": 150},  # fine
                {"distance_m": 200, "duration_sec": 100, "avg_hr": 150},
                {"distance_m": 5000, "duration_sec": 600, "avg_hr": 150},   # 2:00 per km
                {"distance_m": 5000, "duration_sec": 1800, "avg_hr": None}]
        self.assertEqual(len(app["odd_runs"](runs)), 3)


if __name__ == "__main__":
    unittest.main()

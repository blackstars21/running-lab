"""Simple test: can the app read a small, made-up TCX run file correctly?

app.py starts the website the moment it is imported, so we load its code
without that final start-up line.
"""
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app.py"


def load_app_functions() -> dict:
    lines = APP.read_text(encoding="utf-8").rstrip().splitlines()
    assert lines[-1].strip() == "main()", "expected app.py to end with main()"
    ns = {"__name__": "app_under_test"}
    exec(compile("\n".join(lines[:-1]), str(APP), "exec"), ns)
    return ns


def make_tcx(n_points: int = 60) -> bytes:
    """A fake 60-second run: 1 reading per second, 3 m/s, heart rate rising 140 -> 150."""
    points = []
    for i in range(n_points):
        points.append(
            f"<Trackpoint><Time>2026-12-01T10:00:{i:02d}Z</Time>"
            f"<DistanceMeters>{i * 3.0}</DistanceMeters>"
            f"<HeartRateBpm><Value>{140 + i // 6}</Value></HeartRateBpm></Trackpoint>"
        )
    xml = (
        '<?xml version="1.0"?>'
        '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">'
        '<Activities><Activity Sport="Running"><Lap><Track>'
        + "".join(points)
        + "</Track></Lap></Activity></Activities></TrainingCenterDatabase>"
    )
    return xml.encode("utf-8")


class TcxParsingTest(unittest.TestCase):
    def test_reads_a_simple_tcx_file(self):
        app = load_app_functions()
        df, meta = app["parse_workout_bytes"](make_tcx(), "fake_run.tcx")

        self.assertEqual(len(df), 60)                      # every reading was kept
        self.assertEqual(meta["sport"], "running")         # sport label read
        self.assertTrue(meta["is_indoor"])                 # no GPS in file -> treated as indoor
        self.assertAlmostEqual(meta["distance_m"], 177.0, places=0)  # 59 steps x 3 m
        self.assertAlmostEqual(meta["duration_sec"], 59.0, places=0)
        self.assertEqual(meta["max_hr"], 149)              # highest heart rate in file
        self.assertTrue(139 < meta["avg_hr"] < 150)        # average is sensible
        self.assertAlmostEqual(df["speed_ms"].median(), 3.0, delta=0.3)  # ~3 m/s

    def test_keeps_points_whose_times_are_written_in_two_ways(self):
        raw = make_tcx().decode()
        for sec in range(1, 60, 2):
            raw = raw.replace(f"10:00:{sec:02d}Z", f"10:00:{sec:02d}.000Z")
        df, _ = load_app_functions()["parse_workout_bytes"](raw.encode(), "mixed.tcx")
        self.assertEqual(len(df), 60)


if __name__ == "__main__":
    unittest.main()

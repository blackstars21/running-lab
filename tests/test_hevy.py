"""Tests for the Hevy reader, using made-up data (never the real export)."""
import unittest

from tests.test_tcx import load_app_functions

HEADER = ('"title","start_time","end_time","description","exercise_title","superset_id",'
          '"exercise_notes","set_index","set_type","weight_kg","reps","distance_km",'
          '"duration_seconds","rpe"\n')


def row(start, exercise, index, kind, weight, reps):
    return f'"Test","{start}","{start}","","{exercise}",,"",{index},"{kind}",{weight},{reps},,,\n'


class HevyReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parse = staticmethod(load_app_functions()["parse_hevy_csv"])

    def test_reads_sets(self):
        newer = row("8 Dec 2026, 18:17", "Squat", 0, "warmup", 20, 8) + row("8 Dec 2026, 18:17", "Squat", 1, "normal", 42.5, 5)
        older = row("2 Dec 2026, 07:00", "Leg Raise", 0, "normal", "", 12)
        df = self.parse((HEADER + newer + older + older).encode("utf-8"))

        self.assertEqual(len(df), 3)                                   # repeated row counted once
        self.assertEqual(list(df["date"]), ["2026-12-02", "2026-12-08", "2026-12-08"])  # oldest first
        self.assertEqual(list(df["set_type"]), ["normal", "warmup", "normal"])
        self.assertEqual(df["weight_kg"].iloc[2], 42.5)
        self.assertTrue(df["weight_kg"].isna().iloc[0])                # no weight stays blank

    def test_reads_newer_date_style(self):
        text = (row("Dec 13, 2026, 5:35 PM", "Squat", 0, "normal", 40, 5)
                + row("8 Dec 2026, 18:17", "Squat", 0, "normal", 40, 5))
        df = self.parse((HEADER + text).encode("utf-8"))
        self.assertEqual(list(df["date"]), ["2026-12-08", "2026-12-13"])
        self.assertEqual(df["start_time"].iloc[1].hour, 17)            # 5:35 PM is 17:35

    def test_rejects_unreadable_date(self):
        with self.assertRaises(ValueError):
            self.parse((HEADER + row("yesterday", "Squat", 0, "normal", 40, 5)).encode("utf-8"))

    def test_rejects_a_file_cut_off_part_way(self):
        whole = HEADER + row("8 Dec 2026, 18:17", "Squat", 0, "normal", 60, 5)
        with self.assertRaises(ValueError):
            self.parse(whole[:whole.index(",60,") + 2].encode("utf-8"))  # ends "...,6": not a 6 kg set

    def test_rejects_other_files(self):
        with self.assertRaises(ValueError):
            self.parse(b"a,b\n1,2\n")


if __name__ == "__main__":
    unittest.main()

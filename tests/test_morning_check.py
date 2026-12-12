"""Tests for the morning check, using made-up entries."""
import importlib.util
import unittest
from datetime import date
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "pages" / "Morning_check.py"
spec = importlib.util.spec_from_file_location("morning_check", PAGE)
morning = importlib.util.module_from_spec(spec)
spec.loader.exec_module(morning)


class MorningCheckTest(unittest.TestCase):
    def test_second_save_for_a_day_replaces_the_first(self):
        first = morning.make_entry(date(2026, 12, 2), 3, 7.5, 4)
        entries = morning.put_entry([], first)
        entries = morning.put_entry(entries, morning.make_entry(date(2026, 12, 1), 1, 8.0, 2))
        entries = morning.put_entry(entries, morning.make_entry(date(2026, 12, 2), 5, 6.0, 7))
        self.assertEqual([(e["date"], e["soreness"]) for e in entries], [("2026-12-01", 1), ("2026-12-02", 5)])

    def test_rejects_missing_sleep_and_silly_numbers(self):
        for soreness, hours, tired in ((3, None, 4), (11, 7, 4), (3, 25, 4), (3, 7, -1)):
            with self.assertRaises(ValueError):
                morning.make_entry(date(2026, 12, 1), soreness, hours, tired)


if __name__ == "__main__":
    unittest.main()

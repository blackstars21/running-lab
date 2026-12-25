"""Tests for the pain log, using made-up entries in a temporary folder."""
import importlib.util
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import log_common

PAGE = Path(__file__).resolve().parent.parent / "log_tabs" / "pain.py"
spec = importlib.util.spec_from_file_location("pain_log", PAGE)
pain_log = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pain_log)


class PainLogTest(unittest.TestCase):
    def test_saved_entry_reads_back(self):
        entry = pain_log.make_entry(date(2026, 12, 1), 4, " left knee ", 2.5, "Blue pair", None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ian" / "pain_log.json"
            log_common.save_log(path, [entry])
            # sync switched off, so a test can never reach a real GitHub repo
            with mock.patch.object(log_common, "_setting", lambda name, default=None: default):
                saved = log_common.load_log(path)
        self.assertEqual(saved, [entry])
        self.assertEqual((saved[0]["where"], saved[0]["start_km"]), ("left knee", 2.5))

    def test_no_pain_needs_no_details(self):
        entry = pain_log.make_entry(date(2026, 12, 1), 0, "", None, "Blue pair", True)
        self.assertEqual((entry["where"], entry["start_km"], entry["gone_next_morning"]), ("", None, None))

    def test_details_typed_with_the_slider_left_at_zero_are_not_thrown_away(self):
        for where, km in (("knee", None), ("", 3.5)):
            with self.assertRaises(ValueError):
                pain_log.make_entry(date(2026, 12, 1), 0, where, km, "", None)

    def test_pain_needs_a_place_and_a_sensible_score(self):
        for pain, where in ((3, "  "), (11, "knee")):
            with self.assertRaises(ValueError):
                pain_log.make_entry(date(2026, 12, 1), pain, where, None, "", None)

    def test_only_entries_on_the_longest_run_of_a_week_are_charted(self):
        runs = [(date(2026, 11, 30), 3.0), (date(2026, 12, 6), 8.0),   # same week: 8 km is the long run
                (date(2026, 12, 8), 5.0)]                              # next week
        entries = [pain_log.make_entry(date(2026, 12, d), 3, "knee", 2.0, "", None) for d in (8, 6)]
        entries.append(pain_log.make_entry(date(2026, 11, 30), 3, "knee", 1.0, "", None))  # short run
        entries.append(pain_log.make_entry(date(2026, 12, 9), 3, "knee", 1.0, "", None))   # no run
        rows = pain_log.long_run_pain(entries, runs)
        self.assertEqual([(r["date"], r["run_km"]) for r in rows], [("2026-12-06", 8.0), ("2026-12-08", 5.0)])


if __name__ == "__main__":
    unittest.main()

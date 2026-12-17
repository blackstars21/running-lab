"""Tests for the morning-check line on the Today tab, using made-up data."""
import unittest
from datetime import date

from nav import morning_line


class MorningLineTest(unittest.TestCase):
    def test_not_logged_yet(self):
        icon, text, done = morning_line(date(2026, 12, 13), [])
        self.assertIn("not logged", text)
        self.assertFalse(done)

    def test_done_shows_the_numbers(self):
        morning = [{"date": "2026-12-13", "soreness": 2, "hours_slept": 7.5, "tiredness": 3}]
        icon, text, done = morning_line(date(2026, 12, 13), morning)
        self.assertTrue(done)
        self.assertIn("soreness 2/10, slept 7.5 h", text)

    def test_another_day_does_not_count(self):
        morning = [{"date": "2026-12-12", "soreness": 2, "hours_slept": 7.5, "tiredness": 3}]
        self.assertFalse(morning_line(date(2026, 12, 13), morning)[2])


if __name__ == "__main__":
    unittest.main()

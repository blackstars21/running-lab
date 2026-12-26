"""The Today tab's run card, and what moved to More (made-up data only)."""
import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from streamlit.testing.v1 import AppTest

from test_tcx import APP, load_app_functions


class TodaysRunTest(unittest.TestCase):
    def setUp(self):
        self.app = load_app_functions()

    def card(self, day, runs=()):
        return self.app["todays_run_html"](day, list(runs))

    def test_threshold_day_shows_the_reps_with_the_plans_pace_and_cap(self):
        html = self.card(date(2026, 12, 22))  # Tuesday, week 2
        for part in ("Threshold", "4 × 1 km", "5:36 /km", "10.7 km/h", "Up to 178 bpm"):
            self.assertIn(part, html)
        self.assertIn("5:43 /km", self.card(date(2027, 1, 26)))  # week 7: 2 km reps are slower

    def test_easy_day_shows_the_heart_rate_range(self):
        html = self.card(date(2026, 12, 24))
        self.assertIn("25 min", html)
        self.assertIn("140–153 bpm", html)

    def test_long_run_is_offered_on_both_weekend_days(self):
        sat, sun = self.card(date(2026, 12, 26)), self.card(date(2026, 12, 27))
        self.assertIn("8 km", sat)
        self.assertIn("today or tomorrow", sat)
        self.assertIn("Only if you didn&#x27;t run it yesterday", sun)
        self.assertIn("Under 153 bpm", sat)
        self.assertIn("7:00 /km for the last 2 km", self.card(date(2027, 1, 16)))  # week 5

    def test_calibration_and_race_day_do_not_invent_a_heart_rate(self):
        self.assertIn("Calibration", self.card(date(2027, 1, 5)))
        for day in (date(2027, 1, 5), date(2027, 3, 21)):
            self.assertIn("No target", self.card(day))
        self.assertIn("Race day", self.card(date(2027, 3, 21)))

    def test_no_card_on_a_day_without_a_run(self):
        for day in (date(2026, 12, 23), date(2026, 12, 15), date(2026, 12, 12), date(2027, 3, 20), date(2027, 3, 22)):
            self.assertEqual(self.card(day), "")

    def test_every_day_of_the_plan_draws_and_agrees_with_the_week(self):
        weeks, start = self.app["RACE_WEEKS"], self.app["PLAN_START"]
        for i in range(-3, 14 * 7 + 3):
            day = start + timedelta(days=i)
            self.card(day)
            p = self.app["planned_run"](day)
            if p and p["name"] == "Long run":
                self.assertTrue(weeks[i // 7][2].startswith(p["what"]))

    def test_a_session_without_a_known_pace_does_not_break_the_page(self):
        weeks = self.app["RACE_WEEKS"]
        for text in ("30 min tempo", "3 × 1.5 km", "Rest"):
            with self.subTest(text), mock.patch.dict(self.app["planned_run"].__globals__,
                                                     RACE_WEEKS=[(text, *w[1:]) for w in weeks]):
                html = self.card(date(2026, 12, 22))
                self.assertIn(text, html)
                self.assertNotIn("km/h for each rep", html)

    def test_a_run_logged_today_is_mentioned(self):
        run = {"start_time_utc": "2026-12-25T23:00:00Z", "distance_m": 6500, "sport": "running"}  # 7 am on the 26th here
        self.assertIn("Already logged today: 6.5 km", self.card(date(2026, 12, 26), [run]))
        self.assertNotIn("logged", self.card(date(2026, 12, 27), [run]))


class WholeAppTest(unittest.TestCase):
    """The real page, opened in an empty temporary folder."""

    def setUp(self):
        tmp, old = tempfile.TemporaryDirectory(), os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        self.at = AppTest.from_file(str(APP), default_timeout=120).run()
        self.assertFalse(self.at.exception)

    def test_run_card_then_reminder_then_its_button(self):
        order = []
        for el in self.at.tabs[0]:
            if el.type == "button":
                order.append(el.key)
            elif el.type == "markdown":
                order += [name for name, end in (("trun", '"'), ("mstat", " ")) if f'{name}{end}' in el.value]
        run_today = load_app_functions()["planned_run"](date.today())
        self.assertEqual(order[:3 if run_today else 2], ["trun", "mstat", "log_Morning"][0 if run_today else 1:])
        self.assertEqual(order.count("log_Morning"), 1)

    def test_status_labels_are_only_in_more(self):
        shown = lambda place: sum("cal stages</span>" in m.value for m in place.markdown)  # noqa: E731
        self.assertEqual((shown(self.at), shown(self.at.tabs[-1])), (1, 1))


if __name__ == "__main__":
    unittest.main()

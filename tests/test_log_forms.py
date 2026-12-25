"""The log forms, filled in and saved in a temporary folder (made-up entries, no GitHub)."""
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import log_common


def page(name):
    exec(f"from log_tabs import {name} as tab\ntab.main()")


class LogFormTest(unittest.TestCase):
    def setUp(self):
        tmp, old = tempfile.TemporaryDirectory(), os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        for patch in (mock.patch.object(log_common, "_setting", lambda name, default=None: default),
                      mock.patch.object(log_common, "today", lambda: self.day)):
            patch.start()
            self.addCleanup(patch.stop)
        self.day = date(2027, 1, 5)

    def open(self, name):
        return AppTest.from_function(page, args=(name,), default_timeout=60).run()

    def saved(self, name):
        return json.loads(Path(f"data/ian/{name}_log.json").read_text())

    def fill_morning(self, at, sore=2, tired=0):
        at.number_input[0].set_value(7.0)
        for chips, value in zip(at.pills, (sore, tired)):
            if value is not None:
                chips.set_value(value)

    def test_morning_scores_must_be_tapped_and_a_tapped_zero_is_saved(self):
        at = self.open("morning")
        self.fill_morning(at, sore=None, tired=None)
        at.button[0].click().run()
        self.assertIn("soreness and tiredness", at.error[0].value)
        self.assertFalse(Path("data/ian/morning_log.json").exists())
        self.fill_morning(at, sore=0, tired=10)
        at.button[0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual([(e["soreness"], e["tiredness"]) for e in self.saved("morning")], [(0, 10)])

    def test_yesterdays_scores_are_not_left_selected_the_next_day(self):
        at = self.open("morning")
        self.fill_morning(at)
        at.button[0].click().run()
        self.day = date(2027, 1, 6)
        at.run()
        self.assertEqual([c.value for c in at.pills], [None, None])
        self.assertIsNone(at.number_input[0].value)

    def test_the_date_on_screen_is_saved_when_midnight_passes(self):
        at = self.open("morning")
        at.date_input[0].set_value(date(2027, 1, 3))
        self.fill_morning(at)
        self.day = date(2027, 1, 6)
        at.button[0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(self.saved("morning")[0]["date"], "2027-01-03")

    def test_a_page_left_open_overnight_moves_on_to_the_new_day(self):
        at = self.open("morning")
        self.day = date(2027, 1, 6)
        self.assertEqual(at.run().date_input[0].value, date(2027, 1, 6))

    def test_saving_stays_on_the_same_tab(self):
        at = self.open("pain")
        at.button[0].click().run()
        self.assertEqual(self.saved("pain")[0]["date"], "2027-01-05")
        self.assertEqual(at.session_state["_log_tab"], "Pain")


if __name__ == "__main__":
    unittest.main()

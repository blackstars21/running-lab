"""Heart rate from pace: the target can be typed as pace or as speed. Made-up calibration only."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parent.parent / "app.py"
STAGES = [{"date": "2026-12-01", "env": env, "speed_kmh": v, "pace": "", "hr": hr, "note": "made up"}
          for env in ("Indoor", "Outdoor") for v, hr in ((8.5, 135), (9.5, 148), (10.5, 160), (11.5, 171))]


class PaceSpeedInputTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, self.old)
        Path("data/ian").mkdir(parents=True)
        Path("data/ian/calibration.json").write_text(json.dumps(STAGES), encoding="utf-8")
        self.at = AppTest.from_file(str(APP), default_timeout=120).run()
        self.assertFalse(self.at.exception)

    def hero(self):
        return next(m.value for m in self.at.markdown if 'class="hero"' in m.value)

    def test_speed_and_the_same_pace_give_the_same_heart_rate(self):
        self.at.session_state["solver_dir_ian"] = "hr"
        self.at.session_state["pmin_ian"] = 5
        self.at.session_state["psec_ian"] = 0
        self.at.run()
        self.assertFalse(self.at.exception)
        by_pace = self.hero()
        self.at.session_state["pace_unit_ian"] = "speed"
        self.at.session_state["pspd_ian"] = 12.0  # 5:00 /km is exactly 12 km/h
        self.at.run()
        self.assertFalse(self.at.exception)
        self.assertIn("Speed (km/h)", [n.label for n in self.at.number_input])
        self.assertEqual(self.hero(), by_pace)


if __name__ == "__main__":
    unittest.main()

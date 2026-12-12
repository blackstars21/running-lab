"""The delete list must delete the entry you picked, even if the list changed meanwhile."""
import json
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


def screen(folder):
    import json
    from pathlib import Path

    import log_common

    path = Path(folder) / "made_up_log.json"
    log_common.delete_box(path, json.loads(path.read_text()), "id", lambda e: e["id"])


class DeleteBoxTest(unittest.TestCase):
    def test_a_new_entry_does_not_change_which_one_is_deleted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "made_up_log.json"
            path.write_text(json.dumps([{"id": "old"}, {"id": "recent"}]))
            at = AppTest.from_function(screen, args=(folder,), default_timeout=60).run()
            at.selectbox[0].set_value("old").run()
            path.write_text(json.dumps([{"id": "old"}, {"id": "recent"}, {"id": "from phone"}]))
            at.button[0].click().run()
            self.assertEqual([e["id"] for e in json.loads(path.read_text())], ["recent", "from phone"])


if __name__ == "__main__":
    unittest.main()

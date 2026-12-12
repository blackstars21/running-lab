"""Telemetry blocks for the Coach prompt can be as short as 10 s (made-up readings)."""
import unittest

import pandas as pd

from test_tcx import load_app_functions


class TelemetryBlockTest(unittest.TestCase):
    def test_ten_second_blocks_really_are_ten_seconds(self):
        f = load_app_functions()["telemetry_block_index"]
        got = f(pd.Series([0, 9, 10, 19, 20, 29, 30]), 10).tolist()
        self.assertEqual(got, [0, 0, 1, 1, 2, 2, 3])

    def test_the_usual_sizes_still_work(self):
        f = load_app_functions()["telemetry_block_index"]
        self.assertEqual(f(pd.Series([0, 59, 60, 119, 120]), 60).tolist(), [0, 0, 1, 1, 2])
        self.assertEqual(f(pd.Series([0, 29, 30]), 30).tolist(), [0, 0, 1])


if __name__ == "__main__":
    unittest.main()

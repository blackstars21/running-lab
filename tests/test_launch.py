"""Tests for the double-click launcher. Nothing is started or stopped."""
import unittest
from unittest import mock

import launch


class LaunchTest(unittest.TestCase):
    def test_only_this_computer_can_reach_the_app(self):
        command = launch.server_command()
        self.assertEqual(command[command.index("--server.address") + 1], "localhost")

    def test_stop_kills_nothing_when_the_app_is_not_running(self):
        with mock.patch.object(launch, "running", return_value=False), \
                mock.patch.object(launch, "tell"), mock.patch.object(launch.subprocess, "run") as run:
            launch.stop_app()
        run.assert_not_called()

    def test_a_running_app_is_not_started_twice(self):
        with mock.patch.object(launch, "running", return_value=True), mock.patch.object(launch, "start") as start, \
                mock.patch.object(launch, "find_brave", return_value="brave.exe"), \
                mock.patch.object(launch.subprocess, "Popen") as popen:
            launch.open_app()
        start.assert_not_called()
        self.assertIn("--app=http://localhost:8765", popen.call_args.args[0])


if __name__ == "__main__":
    unittest.main()

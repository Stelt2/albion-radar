"""Headless tests for the distance text and the debug log."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ass_radar.relay.gui import RadarGui
from ass_radar.relay.run_log import MAX_LOG_BYTES, append_log


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value


class NextTargetTextTests(unittest.TestCase):
    def make_gui(self) -> RadarGui:
        gui = RadarGui.__new__(RadarGui)
        gui._auto_move_enabled = True
        gui._auto_move_phase = "travel"
        gui._target_resource = {
            "id": 7,
            "x": 320.0,
            "y": 0.0,
            "type": "log",
            "tier": 5,
        }
        gui._path_arrived = False
        gui._path_unreachable = False
        gui._world_waypoints = lambda: []
        return gui

    def test_text_from_a_straight_walk(self) -> None:
        gui = self.make_gui()
        text = gui._next_target_line({"localPlayer": {"x": 0.0, "y": 0.0}})
        self.assertEqual(text, "Next target: log T5, 320 m, about 40 s")

    def test_text_follows_the_route_and_the_player(self) -> None:
        gui = self.make_gui()
        gui._world_waypoints = lambda: [(160.0, 0.0), (320.0, 0.0)]
        text = gui._next_target_line({"localPlayer": {"x": 40.0, "y": 0.0}})
        self.assertEqual(text, "Next target: log T5, 280 m, about 35 s")

    def test_no_text_when_auto_move_is_off(self) -> None:
        gui = self.make_gui()
        gui._auto_move_enabled = False
        self.assertEqual(gui._next_target_line({"localPlayer": {"x": 0.0, "y": 0.0}}), "")

    def test_no_text_when_gathering_or_arrived(self) -> None:
        gui = self.make_gui()
        gui._auto_move_phase = "gathering"
        self.assertEqual(gui._next_target_line({"localPlayer": {"x": 0.0, "y": 0.0}}), "")
        gui._auto_move_phase = "travel"
        gui._path_arrived = True
        self.assertEqual(gui._next_target_line({"localPlayer": {"x": 0.0, "y": 0.0}}), "")


class RunLogTests(unittest.TestCase):
    def test_line_and_rotation(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "logs" / "run.log"
            self.assertTrue(append_log("target picked", "log T5", path=path))
            self.assertIn("target picked | log T5", path.read_text(encoding="utf-8"))
            path.write_text("x" * MAX_LOG_BYTES, encoding="utf-8")
            self.assertTrue(append_log("stop", "manual stop", path=path))
            backup = path.with_name(path.name + ".1")
            self.assertTrue(backup.is_file())
            self.assertNotIn("x" * 10, path.read_text(encoding="utf-8"))

    def test_gui_log_follows_the_switch(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        gui._last_action = "start"
        gui._debug_log_enabled = FakeVar(False)
        with patch("ass_radar.relay.gui.append_log") as append:
            gui._log("stop", "manual stop")
            append.assert_not_called()
            gui._debug_log_enabled = FakeVar(True)
            gui._log("stop", "manual stop")
        append.assert_called_once_with("stop", "manual stop")

    def test_crash_report_has_time_last_action_and_error(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        gui._last_action = "gather start: ore T5"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "crash.txt"
            with patch("ass_radar.relay.gui.crash_report_path", return_value=path):
                gui._write_crash_report(RuntimeError("boom"))
            text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("time: "))
        self.assertIn("last action: gather start: ore T5", text)
        self.assertIn("error: RuntimeError: boom", text)


if __name__ == "__main__":
    unittest.main()

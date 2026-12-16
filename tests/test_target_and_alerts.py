"""Headless tests for the distance text, the rare alert and the debug log."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from ass_radar.relay.gui import RadarGui
from ass_radar.relay.run_log import MAX_LOG_BYTES, append_log


def _play_bell(sound, volume, *, bell=None):
    """Fake sound player: count the alert without making a sound."""
    if bell is not None:
        bell()
    return True


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value


class FakeRoot:
    def __init__(self) -> None:
        self.bells = 0

    def bell(self) -> None:
        self.bells += 1


class FakeFrame:
    def __init__(self) -> None:
        self.bg = ""

    def configure(self, **kwargs) -> None:
        self.bg = kwargs.get("bg", self.bg)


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


class RareAlertTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch("ass_radar.relay.gui.play_alert", side_effect=_play_bell)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_gui(self, enabled: bool = True) -> RadarGui:
        gui = RadarGui.__new__(RadarGui)
        gui._lock = threading.Lock()
        gui._status_override = None
        gui._dirty = False
        gui._rare_alert_enabled = FakeVar(enabled)
        gui._rare_alert_ids = {}
        gui._rare_alert_started_at = None
        gui._player_alert_active = False
        gui._header_border = FakeFrame()
        gui._root = FakeRoot()
        gui._debug_log_enabled = FakeVar(False)
        gui._last_action = "start"
        return gui

    @staticmethod
    def rare_node() -> dict:
        return {
            "resources": [
                {"id": 3, "kind": "resource", "type": "ore", "tier": 7, "x": 1.0, "y": 2.0}
            ]
        }

    def test_rare_node_rings_once_and_shows_status(self) -> None:
        gui = self.make_gui()
        snapshot = self.rare_node()
        gui._update_rare_alert(snapshot)
        self.assertEqual(gui._root.bells, 1)
        self.assertIn("Rare alert", gui._status_override)
        self.assertIsNotNone(gui._rare_alert_started_at)
        gui._update_rare_alert(snapshot)
        self.assertEqual(gui._root.bells, 1)

    def test_boss_mob_rings(self) -> None:
        gui = self.make_gui()
        snapshot = {
            "mobs": [
                {"id": 4, "kind": "mob", "label": "Ancient Boss", "x": 1.0, "y": 2.0}
            ]
        }
        gui._update_rare_alert(snapshot)
        self.assertEqual(gui._root.bells, 1)

    def test_normal_node_does_not_ring(self) -> None:
        gui = self.make_gui()
        snapshot = {
            "resources": [
                {"id": 5, "kind": "resource", "type": "ore", "tier": 5, "x": 1.0, "y": 2.0}
            ],
            "mobs": [{"id": 6, "kind": "mob", "label": "Wolf", "x": 1.0, "y": 2.0}],
        }
        gui._update_rare_alert(snapshot)
        self.assertEqual(gui._root.bells, 0)
        self.assertIsNone(gui._status_override)

    def test_switch_off_does_not_ring(self) -> None:
        gui = self.make_gui(enabled=False)
        gui._update_rare_alert(self.rare_node())
        self.assertEqual(gui._root.bells, 0)
        self.assertIsNone(gui._status_override)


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

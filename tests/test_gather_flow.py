"""Headless tests for the resource gather step in ``RadarGui``.

These tests do not open a Tk window, do not send gamepad input to Windows and
do not need the game. They build a ``RadarGui`` without ``__init__`` and drive
``_begin_gathering`` / ``_update_gathering`` with fake snapshots.
"""

import threading
import time
import unittest
from types import SimpleNamespace

from ass_radar.relay.gui import GATHER_MAX_PRESSES, RadarGui


class FakeGamepad:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def release(self) -> None:
        self.calls.append(("release",))

    def set_directions(self, directions, speed: float = 1.0) -> None:
        self.calls.append(("move", tuple(directions), speed))

    def press_right_bumper(self) -> None:
        self.calls.append(("bumper",))

    def tap_left_thumb(self) -> None:
        self.calls.append(("thumb",))

    def count(self, name: str) -> int:
        return len([call for call in self.calls if call[0] == name])


class FakeButton:
    def __init__(self) -> None:
        self.text = "Start auto move"

    def configure(self, **kwargs) -> None:
        self.text = kwargs.get("text", self.text)


class FakeRoot:
    def __init__(self) -> None:
        self.bells = 0

    def bell(self) -> None:
        self.bells += 1


def make_gui(player: tuple[float, float] = (0.0, 0.0)) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._lock = threading.Lock()
    gui._status_override = None
    gui._dirty = True
    gui._status_var = SimpleNamespace(set=lambda _value: None)
    gui._root = FakeRoot()
    gui._auto_move_button = FakeButton()
    gui._virtual_gamepad = FakeGamepad()
    # extent / grid_width = 5.0 world units per cell, so "in reach" is 4.0.
    gui._map_alignment = SimpleNamespace(active_bounds=SimpleNamespace(extent=1000.0))
    gui._grid_width = 200
    gui._grid_height = 200
    gui._under_attack_alert_active = False
    gui._auto_move_enabled = True
    gui._auto_move_phase = "travel"
    gui._gather_target = None
    gui._gather_deadline = None
    gui._gather_cluster_ids = set()
    gui._gather_presses = 0
    gui._gather_next_press_at = None
    gui._remount_deadline = None
    gui._selected_resource_id = 1
    gui._path_goal_grid = (1, 1)
    gui._waypoints = [(1, 1)]
    gui._path_arrived = True
    gui._path_unreachable = False
    gui._final_approach_active = True
    gui._approach_started_at = 1.0
    gui._active_speed = 0.0
    return gui


def snapshot(resources, player=(10.0, 10.0)):
    return {
        "localPlayer": {"x": player[0], "y": player[1], "underAttack": False},
        "resources": resources,
    }


TARGET = {"id": 1, "type": "log", "tier": 5, "x": 10.0, "y": 10.0}
NEIGHBOUR = {"id": 2, "type": "log", "tier": 5, "x": 10.4, "y": 10.3}
FAR_NODE = {"id": 9, "type": "log", "tier": 5, "x": 40.0, "y": 40.0}


class GatherClusterTests(unittest.TestCase):
    def test_gathering_starts_with_the_whole_cluster(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_cluster_ids, {1, 2})
        self.assertEqual(gui._gather_presses, 1)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_neighbour_taken_ends_the_gather(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._update_gathering(snapshot([TARGET]))
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertEqual(gui._virtual_gamepad.count("thumb"), 1)

    def test_original_target_taken_ends_the_gather(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._update_gathering(snapshot([NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "post_gather")

    def test_unchanged_cluster_in_reach_does_not_press_again(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._gather_next_press_at = 0.0  # confirm window already passed
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_presses, 1)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)

    def test_out_of_reach_presses_again(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR], player=(40.0, 40.0)), TARGET)
        gui._gather_next_press_at = 0.0
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR], player=(40.0, 40.0)))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_presses, 2)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertGreaterEqual(gui._virtual_gamepad.count("move"), 1)

    def test_out_of_reach_after_last_press_stops_auto_move(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR], player=(40.0, 40.0)), TARGET)
        gui._gather_presses = GATHER_MAX_PRESSES
        gui._gather_next_press_at = 0.0
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR], player=(40.0, 40.0)))
        self.assertFalse(gui._auto_move_enabled)
        self.assertEqual(gui._auto_move_button.text, "Start auto move")
        self.assertIn("could not reach", gui._status_override or "")

    def test_post_gather_returns_to_travel_and_forgets_the_target(self) -> None:
        gui = make_gui()
        gui._auto_move_phase = "post_gather"
        gui._remount_deadline = time.monotonic() - 1.0
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertIsNone(gui._selected_resource_id)
        self.assertIsNone(gui._gather_target)
        self.assertEqual(gui._waypoints, [])

    def test_gather_timeout_falls_back_to_post_gather(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._gather_deadline = time.monotonic() - 1.0
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "post_gather")


if __name__ == "__main__":
    unittest.main()

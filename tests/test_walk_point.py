"""Headless tests for the walk to a clicked map point.

These tests do not open a Tk window and do not send gamepad input. They build a
``RadarGui`` without ``__init__``, use a fake window and a flat walkable grid.
"""

import math
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ass_radar.relay.gui import RadarGui

GRID_SIZE = 100
EXTENT = 1000.0


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value

    def set(self, value) -> None:
        self._value = value


class FakeButton:
    def __init__(self) -> None:
        self.text = "Start auto move"

    def configure(self, **kwargs) -> None:
        self.text = kwargs.get("text", self.text)


class FakeTransform:
    def world_to_screen(self, wx, wy):
        return (wx, wy)

    def screen_to_world(self, sx, sy):
        return (sx, sy)


def make_grid(blocked=()) -> list[list[bool]]:
    grid = [[True] * GRID_SIZE for _ in range(GRID_SIZE)]
    for gx, gy in blocked:
        grid[gy][gx] = False
    return grid


def make_gui(grid=None) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._lock = threading.Lock()
    gui._latest_snapshot = {"localPlayer": {"x": 0.0, "y": 0.0}}
    gui._status_override = None
    gui._dirty = False
    gui._map_alignment = SimpleNamespace(
        active_bounds=SimpleNamespace(extent=EXTENT, center_x=0.0, center_y=0.0),
        active_zone_id="zone",
        active_session_id=1,
        active_mask_is_explicit=False,
        active_mask_image=None,
    )
    gui._grid_zone_key = ("zone", 1, False)
    gui._walkable_grid = grid if grid is not None else make_grid()
    gui._grid_width = GRID_SIZE
    gui._grid_height = GRID_SIZE
    gui._walk_point = None
    gui._target_resource = None
    gui._selected_resource_id = None
    gui._logged_target_id = None
    gui._waypoints = []
    gui._path_goal_grid = None
    gui._path_arrived = False
    gui._path_unreachable = False
    gui._final_approach_active = False
    gui._approach_started_at = None
    gui._active_dirs = []
    gui._active_speed = 1.0
    gui._auto_move_enabled = False
    gui._auto_move_phase = "travel"
    gui._gather_target = None
    gui._gather_resume_needed = False
    gui._combat_pause_active = False
    gui._auto_move_button = FakeButton()
    gui._virtual_gamepad = object()
    gui._ensure_virtual_gamepad = lambda: gui._virtual_gamepad
    gui._update_virtual_gamepad = lambda: None
    gui._prepath_target = None
    gui._prepath_waypoints = []
    gui._prepath_goal_grid = None
    gui._prepath_start_grid = None
    gui._cast_spec = None
    gui._cast_release_at = None
    gui._mount_lost_position = None
    gui._mount_return_waypoints = []
    gui._mount_returning = False
    gui._mount_attempts = 0
    gui._mount_press_at = None
    gui._mount_return_started_at = None
    gui._debug_log_enabled = FakeVar(False)
    gui._last_action = "start"
    return gui


class WalkPointTests(unittest.TestCase):
    def test_free_point_starts_a_target_and_a_path(self) -> None:
        gui = make_gui()
        self.assertTrue(gui._walk_to_world_point(320.0, 0.0))
        self.assertTrue(gui._auto_move_enabled)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._auto_move_button.text, "Stop auto move")
        self.assertIsNotNone(gui._walk_point)
        self.assertEqual(gui._target_resource["kind"], "point")
        self.assertTrue(gui._waypoints)
        self.assertIsNotNone(gui._path_goal_grid)
        self.assertIsNone(gui._status_override)
        self.assertTrue(gui._last_action.startswith("walk point"))
        point = gui._walk_point
        self.assertLess(abs(point[0] - 320.0), 6.0)

    def test_clicked_screen_point_is_converted_to_map_coordinates(self) -> None:
        gui = make_gui()
        gui.screen_to_world = lambda sx, sy: (sx * 2.0, sy * 2.0)
        self.assertTrue(gui._start_walk_to_point(160.0, 0.0))
        point = gui._walk_point
        self.assertIsNotNone(point)
        self.assertLess(abs(point[0] - 320.0), 6.0)

    def test_blocked_point_is_moved_to_a_walkable_spot(self) -> None:
        blocked = [(gx, gy) for gx in range(53, 58) for gy in range(48, 53)]
        gui = make_gui(make_grid(blocked))
        self.assertTrue(gui._walk_to_world_point(50.0, 0.0))
        point = gui._walk_point
        self.assertIsNotNone(point)
        gx = (point[0] + EXTENT / 2.0) / EXTENT * GRID_SIZE
        gy = (point[1] + EXTENT / 2.0) / EXTENT * GRID_SIZE
        self.assertTrue(gui._walkable_grid[int(gy)][int(gx)])
        self.assertGreater(math.hypot(point[0] - 50.0, point[1]), 10.0)

    def test_outside_map_point_shows_a_status_line(self) -> None:
        gui = make_gui()
        self.assertFalse(gui._walk_to_world_point(900.0, 0.0))
        self.assertEqual(gui._status_override, "Walk point is outside the map")
        self.assertFalse(gui._auto_move_enabled)
        self.assertEqual(gui._waypoints, [])

    def test_no_path_shows_a_status_line(self) -> None:
        gui = make_gui(make_grid((gx, gy) for gx in range(GRID_SIZE) for gy in range(GRID_SIZE)))
        self.assertFalse(gui._walk_to_world_point(320.0, 0.0))
        self.assertEqual(gui._status_override, "No path to the clicked point")
        self.assertFalse(gui._auto_move_enabled)
        self.assertIsNone(gui._walk_point)
        self.assertEqual(gui._waypoints, [])

    def test_arrival_stops_with_reached_point(self) -> None:
        gui = make_gui()
        gui._auto_move_enabled = True
        gui._walk_point = (320.0, 0.0)
        point = {"id": None, "kind": "point", "x": 320.0, "y": 0.0}
        with patch.object(gui, "_begin_gathering") as gather:
            gui._on_target_arrived({}, point)
        gather.assert_not_called()
        self.assertFalse(gui._auto_move_enabled)
        self.assertEqual(gui._status_override, "Reached point")
        self.assertEqual(gui._auto_move_button.text, "Start auto move")
        self.assertIsNone(gui._walk_point)

    def test_node_arrival_still_starts_the_gather(self) -> None:
        gui = make_gui()
        gui._auto_move_enabled = True
        node = {"id": 9, "kind": "resource", "type": "log", "tier": 5, "x": 5.0, "y": 5.0}
        with patch.object(gui, "_finish_walk_point") as finish, patch.object(
            gui, "_begin_gathering"
        ) as gather:
            gui._on_target_arrived({}, node)
        gather.assert_called_once_with({}, node)
        finish.assert_not_called()

    def test_status_text_shows_the_point_and_the_distance(self) -> None:
        gui = make_gui()
        gui._auto_move_enabled = True
        gui._target_resource = {"id": None, "kind": "point", "x": 320.0, "y": 0.0}
        gui._walk_point = (320.0, 0.0)
        gui._world_waypoints = lambda: []
        text = gui._next_target_line({"localPlayer": {"x": 0.0, "y": 0.0}})
        self.assertEqual(text, "Walking to point 320, 0, 320 m, about 40 s")


class RightClickTests(unittest.TestCase):
    def make_gui(self) -> RadarGui:
        gui = make_gui()
        gui._current_transform = lambda: FakeTransform()
        gui._latest_snapshot = {
            "localPlayer": {"x": 0.0, "y": 0.0},
            "resources": [{"id": 9, "kind": "resource", "type": "log", "x": 100.0, "y": 100.0}],
        }
        gui.recompute_path = Mock()
        gui._start_walk_to_point = Mock()
        return gui

    def test_click_on_a_node_keeps_the_old_behaviour(self) -> None:
        gui = self.make_gui()
        gui._on_right_click(SimpleNamespace(x=100, y=100))
        self.assertEqual(gui._selected_resource_id, 9)
        gui.recompute_path.assert_called_once_with()
        gui._start_walk_to_point.assert_not_called()
        self.assertIsNone(gui._walk_point)

    def test_click_on_empty_map_starts_a_walk(self) -> None:
        gui = self.make_gui()
        gui._on_right_click(SimpleNamespace(x=300, y=300))
        gui._start_walk_to_point.assert_called_once_with(300.0, 300.0)
        gui.recompute_path.assert_not_called()
        self.assertIsNone(gui._selected_resource_id)


if __name__ == "__main__":
    unittest.main()

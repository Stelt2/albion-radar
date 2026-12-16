"""Headless tests for the resource gather step in ``RadarGui``.

These tests do not open a Tk window, do not send gamepad input to Windows and
do not need the game. They build a ``RadarGui`` without ``__init__`` and drive
``_begin_gathering`` / ``_update_gathering`` with fake snapshots.
"""

import math
import threading
import time
import unittest
from types import SimpleNamespace

from ass_radar.relay.gui import (
    GATHER_CORRECTION_TRIES,
    GATHER_MAX_DRY_PRESSES,
    GATHER_MAX_PRESSES,
    GATHER_RETRY_SECONDS,
    GATHER_WRONG_RETRY_SECONDS,
    RadarGui,
)


class FakeGamepad:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        # The player position at the moment of a press, set by the walk tests.
        self.player_position: tuple[float, float] | None = None

    def release(self) -> None:
        self.calls.append(("release",))

    def set_directions(self, directions, speed: float = 1.0) -> None:
        self.calls.append(("move", tuple(directions), speed))

    def press_right_bumper(self) -> None:
        self.calls.append(("bumper", self.player_position))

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
    # These tests do not check sound, so keep the alert silent.
    gui._sound_muted = SimpleNamespace(get=lambda: True)
    gui._auto_move_button = FakeButton()
    gui._virtual_gamepad = FakeGamepad()
    # extent / grid_width = 5.0 world units per cell, so "in reach" is 4.0.
    gui._map_alignment = SimpleNamespace(
        active_bounds=SimpleNamespace(extent=1000.0, center_x=0.0, center_y=0.0),
        active_zone_id=None,
        active_session_id=None,
        active_mask_is_explicit=False,
        active_mask_image=None,
    )
    gui._grid_width = 200
    gui._grid_height = 200
    gui._grid_zone_key = None
    gui._walkable_grid = None
    gui._path_to_resource = SimpleNamespace(get=lambda: True)
    gui._resource_filter = SimpleNamespace(get=lambda: "all")
    gui._tier_vars = {}
    gui._enchant_vars = {}
    gui._unreachable_ids = {}
    gui._prepath_target = None
    gui._prepath_waypoints = []
    gui._prepath_goal_grid = None
    gui._prepath_start_grid = None
    gui._under_attack_alert_active = False
    gui._combat_pause_active = False
    gui._gather_resume_needed = False
    gui._last_snapshot_received_at = time.monotonic()
    gui._cast_spec = None
    gui._cast_confirmed = False
    gui._auto_move_enabled = True
    gui._auto_move_phase = "travel"
    gui._gather_target = None
    gui._gather_cluster_ids = set()
    gui._gather_vicinity_ids = set()
    gui._gather_presses = 0
    gui._gather_corrections = 0
    gui._gather_press_pending = False
    gui._gather_dry_presses = 0
    gui._gather_started_at = None
    gui._gather_amount = None
    gui._gather_last_progress_at = None
    gui._gather_next_press_at = None
    gui._gather_inventory = {}
    gui._gather_last_item_at = None
    gui._gather_last_press_at = None
    gui._gather_nearby_amounts = {}
    gui._gather_harvested_id = None
    gui._gather_selected_started = False
    gui._gather_wrong_retries = 0
    gui._gather_wrong_next_at = None
    gui._gather_check_logged = None
    gui._item_names = {}
    gui._remount_deadline = None
    gui._selected_resource_id = 1
    gui._target_resource = None
    gui._on_movement_step = None
    gui._active_dirs = []
    gui._progress_target_id = None
    gui._last_progress_position = None
    gui._last_progress_at = None
    gui._path_goal_grid = (1, 1)
    gui._waypoints = [(1, 1)]
    gui._path_arrived = True
    gui._path_unreachable = False
    gui._final_approach_active = True
    gui._approach_started_at = 1.0
    gui._active_speed = 0.0
    return gui


def snapshot(resources, player=(10.0, 10.0), under_attack=False, inventory=None):
    data = {
        "localPlayer": {
            "x": player[0],
            "y": player[1],
            "underAttack": under_attack,
        },
        "resources": resources,
    }
    if inventory is not None:
        data["inventory"] = inventory
    return data


TARGET = {"id": 1, "type": "log", "tier": 5, "x": 10.0, "y": 10.0}
NEIGHBOUR = {"id": 2, "type": "log", "tier": 5, "x": 10.4, "y": 10.3}
FAR_NODE = {"id": 9, "type": "log", "tier": 5, "x": 40.0, "y": 40.0}
# Not on the same spot as TARGET (cluster radius 1.0), but close enough that
# the game can grab it instead of TARGET.
WRONG_NODE = {"id": 3, "type": "log", "tier": 5, "x": 12.0, "y": 12.0}


class GatherClusterTests(unittest.TestCase):
    def test_gathering_starts_with_the_whole_cluster(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_cluster_ids, {1, 2})
        self.assertEqual(gui._gather_presses, 1)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_neighbour_taken_presses_the_selected_target_again(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._update_gathering(snapshot([TARGET]))
        # The neighbour was taken, but the selected target still stands.
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_harvested_id, NEIGHBOUR["id"])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)

    def test_original_target_taken_ends_the_gather(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._update_gathering(snapshot([NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "post_gather")

    def test_wrong_nearby_node_taken_presses_again(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, WRONG_NODE]), TARGET)
        self.assertEqual(gui._gather_vicinity_ids, {1, 3})
        # The game mined WRONG_NODE, so TARGET still stands.
        gui._update_gathering(snapshot([TARGET]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._gather_vicinity_ids, {1})

    def test_wrong_nearby_node_taken_does_not_stop_auto_move(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, WRONG_NODE]), TARGET)
        gui._gather_presses = GATHER_MAX_PRESSES
        gui._gather_next_press_at = 0.0
        gui._update_gathering(snapshot([TARGET]))
        # The press limit drops the node, but auto move keeps running.
        self.assertTrue(gui._auto_move_enabled)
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

    def test_out_of_reach_corrects_without_pressing(self) -> None:
        gui = make_gui()
        far = snapshot([TARGET, NEIGHBOUR], player=(40.0, 40.0))
        gui._latest_snapshot = far
        gui._begin_gathering(far, TARGET)
        # The arrival press is held back: the character is not in reach.
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        self.assertTrue(gui._gather_press_pending)
        gui._gather_next_press_at = 0.0
        gui._update_gathering(far)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        self.assertGreaterEqual(gui._virtual_gamepad.count("move"), 1)
        self.assertIn("Too far", gui._status_override or "")

    def test_correction_has_a_limit(self) -> None:
        gui = make_gui()
        far = snapshot([TARGET, NEIGHBOUR], player=(40.0, 40.0))
        gui._latest_snapshot = far
        gui._begin_gathering(far, TARGET)
        gui._gather_next_press_at = 0.0
        for _ in range(GATHER_CORRECTION_TRIES):
            gui._update_gathering(far)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("move"), GATHER_CORRECTION_TRIES)
        # One more tick hits the limit: the node is dropped and travel goes on.
        gui._update_gathering(far)
        self.assertTrue(gui._auto_move_enabled)
        self.assertEqual(gui._virtual_gamepad.count("move"), GATHER_CORRECTION_TRIES)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertIsNone(gui._gather_target)
        self.assertIn(TARGET["id"], gui._unreachable_ids)
        self.assertIn("Could not reach", gui._status_override or "")

    def test_post_gather_returns_to_travel_and_picks_a_target(self) -> None:
        gui = make_gui()
        gui._auto_move_phase = "post_gather"
        gui._remount_deadline = time.monotonic() - 1.0
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertIsNone(gui._gather_target)
        self.assertIsNotNone(gui._target_resource)
        self.assertTrue(gui._waypoints)

    def test_travel_walks_the_last_leg_to_a_node_on_a_blocked_cell(self) -> None:
        gui = make_gui()
        grid = [[True] * 200 for _ in range(200)]
        # The node sits on a blocked cell next to open ground. That cell is
        # allowed, so the route ends on the node, but no wall is crossed.
        grid[102][102] = False
        gui._walkable_grid = grid
        gui._grid_zone_key = (None, None, False)
        gui._update_resource_path(snapshot([TARGET], player=(-400.0, -400.0)))
        self.assertEqual(gui._target_resource["id"], TARGET["id"])
        self.assertEqual(gui._waypoints[-1], (102, 102))
        self.assertTrue(gui._final_approach_active)
        self.assertTrue(gui._active_dirs)

    def test_travel_skips_a_node_deep_inside_a_wall(self) -> None:
        gui = make_gui()
        grid = [[True] * 200 for _ in range(200)]
        for y in range(98, 107):
            for x in range(98, 107):
                grid[y][x] = False
        gui._walkable_grid = grid
        gui._grid_zone_key = (None, None, False)
        gui._update_resource_path(snapshot([TARGET], player=(-400.0, -400.0)))
        self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._active_dirs, [])
        self.assertIn(TARGET["id"], gui._no_route_ids)
        self.assertIn("No walkable path", gui._status_override or "")

    def test_items_during_the_harvest_keep_the_gather(self) -> None:
        gui = make_gui()
        gui._item_names = {100: "T5_WOOD"}
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        # One press harvests the whole node and sends several items.
        for amount in range(1, 4):
            gui._update_gathering(
                snapshot([TARGET, NEIGHBOUR], inventory=[{"itemId": 100, "amount": amount}])
            )
            self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_item_of_another_type_does_not_change_the_gather(self) -> None:
        gui = make_gui()
        gui._item_names = {100: "T5_WOOD", 200: "T5_MAIN_SWORD"}
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._update_gathering(
            snapshot([TARGET, NEIGHBOUR], inventory=[{"itemId": 200, "amount": 1}])
        )
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_node_that_stays_after_a_press_is_pressed_again(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        old = time.monotonic() - (GATHER_RETRY_SECONDS + 1.0)
        gui._gather_last_press_at = old
        gui._gather_last_progress_at = old
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)

    def test_node_reporting_zero_amount_ends_the_gather(self) -> None:
        gui = make_gui()
        node = dict(TARGET, amount=6)
        gui._latest_snapshot = snapshot([node])
        gui._begin_gathering(gui._latest_snapshot, node)
        gui._update_gathering(snapshot([dict(node, amount=0)]))
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_gather_does_not_pick_the_next_node(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR, FAR_NODE]), TARGET)
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR, FAR_NODE]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertIsNone(gui._prepath_target)
        self.assertEqual(gui._prepath_waypoints, [])

    def test_next_node_is_picked_after_the_gather(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR, FAR_NODE]), TARGET)
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR, FAR_NODE]))
        self.assertIsNone(gui._prepath_target)
        gui._update_gathering(snapshot([FAR_NODE]))
        self.assertEqual(gui._auto_move_phase, "post_gather")
        gui._remount_deadline = time.monotonic() - 1.0
        gui._update_gathering(snapshot([FAR_NODE]))
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._target_resource["id"], FAR_NODE["id"])
        self.assertTrue(gui._waypoints)


def walk_to_target(gui: RadarGui, target, start, step: float = 0.5, max_steps: int = 120):
    """Move the player step by step toward ``target`` and return the last point."""
    x, y = start
    for _ in range(max_steps):
        gui._latest_snapshot = snapshot([target], player=(x, y))
        gui._virtual_gamepad.player_position = (x, y)
        gui._update_resource_path(gui._latest_snapshot)
        if gui._auto_move_phase != "travel":
            return (x, y)
        dirs = list(gui._active_dirs)
        if not dirs:
            return (x, y)
        if "right" in dirs:
            x += step
        if "left" in dirs:
            x -= step
        if "down" in dirs:
            y += step
        if "up" in dirs:
            y -= step
    return (x, y)


class GatherReachTests(unittest.TestCase):
    def test_walk_stops_inside_the_gather_reach(self) -> None:
        gui = make_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        # A* snaps the node at (10, 10) to the centre of its cell at (12.5,
        # 12.5), 0.71 cells away. A stop within the arrival radius of that cell
        # leaves the character 0.99 cells from the node, outside the 0.8-cell
        # reach, and the gather press does nothing.
        end = walk_to_target(gui, TARGET, (30.0, 30.0))
        distance = math.hypot(end[0] - TARGET["x"], end[1] - TARGET["y"])
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertLessEqual(distance, gui._gather_reach())
        presses = [call for call in gui._virtual_gamepad.calls if call[0] == "bumper"]
        self.assertEqual(len(presses), 1)
        press_x, press_y = presses[0][1]
        press_distance = math.hypot(press_x - TARGET["x"], press_y - TARGET["y"])
        self.assertLessEqual(press_distance, gui._gather_reach())

    def test_gather_key_is_not_sent_while_out_of_range(self) -> None:
        gui = make_gui()
        far = snapshot([TARGET], player=(40.0, 40.0))
        gui._latest_snapshot = far
        gui._begin_gathering(far, TARGET)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        gui._update_gathering(far)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        self.assertIn("reach", gui._status_override or "")
        # Inside the reach and settled: the owed press goes out once.
        gui._gather_next_press_at = 0.0
        gui._update_gathering(snapshot([TARGET], player=(10.5, 10.0)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertFalse(gui._gather_press_pending)


class GatherWrongNodeTests(unittest.TestCase):
    def test_wrong_nearby_node_gone_out_of_reach_presses_target_after_walk_in(self) -> None:
        gui = make_gui()
        target = dict(TARGET, amount=5)
        wrong = dict(WRONG_NODE, amount=5)
        gui._latest_snapshot = snapshot([target, wrong])
        gui._begin_gathering(gui._latest_snapshot, target)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        # WRONG_NODE was taken while the character drifted out of reach.
        gui._update_gathering(snapshot([target], player=(14.5, 10.0)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._gather_vicinity_ids, {1, 3})
        # Back inside the reach: the target must be pressed at once.
        gui._update_gathering(snapshot([target], player=(10.5, 10.0)))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._gather_vicinity_ids, {1})
        self.assertEqual(gui._status_override, "Nearby node gone; gathering log T5 again")

    def test_wrong_nearby_node_with_zero_charges_presses_target_again(self) -> None:
        gui = make_gui()
        target = dict(TARGET, amount=5)
        wrong = dict(WRONG_NODE, amount=5)
        gui._latest_snapshot = snapshot([target, wrong])
        gui._begin_gathering(gui._latest_snapshot, target)
        gui._update_gathering(
            snapshot(
                [target, dict(wrong, amount=0)],
                inventory=[{"itemId": 100, "amount": 4}],
            )
        )
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], target["id"])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._gather_vicinity_ids, {1})

    def test_nearby_node_seen_after_arrival_still_triggers_again(self) -> None:
        gui = make_gui()
        target = dict(TARGET, amount=5)
        wrong = dict(WRONG_NODE, amount=5)
        gui._latest_snapshot = snapshot([target])
        gui._begin_gathering(gui._latest_snapshot, target)
        self.assertEqual(gui._gather_vicinity_ids, {1})
        # The nearby node shows up in the next snapshot, then it is taken.
        gui._update_gathering(snapshot([target, wrong]))
        self.assertIn(3, gui._gather_vicinity_ids)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        gui._update_gathering(snapshot([target]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._gather_vicinity_ids, {1})

    def test_wrong_node_under_charge_limit_target_still_presses_saved_target(self) -> None:
        gui = make_gui()
        gui._min_node_amount = SimpleNamespace(get=lambda: 4)
        target = dict(TARGET, amount=2)
        wrong = dict(WRONG_NODE, amount=5)
        gui._latest_snapshot = snapshot([target, wrong])
        gui._begin_gathering(gui._latest_snapshot, target)
        gui._update_gathering(snapshot([target], inventory=[{"itemId": 100, "amount": 4}]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], target["id"])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        # The selected target is still gathered until it is depleted.
        gui._update_gathering(snapshot([dict(target, amount=0)]))
        self.assertEqual(gui._auto_move_phase, "post_gather")

    def test_wrong_harvested_id_keeps_retrying_selected_target_press(self) -> None:
        gui = make_gui()
        target = dict(TARGET, amount=8)
        wrong = dict(WRONG_NODE, amount=5)
        gui._latest_snapshot = snapshot([target, wrong])
        gui._begin_gathering(gui._latest_snapshot, target)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        # The wrong node is gone and the selected node keeps all 8 charges.
        tick = snapshot([target], inventory=[{"itemId": 100, "amount": 4}])
        gui._update_gathering(tick)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_harvested_id, WRONG_NODE["id"])
        self.assertEqual(gui._gather_presses, 2)
        self.assertEqual(gui._gather_wrong_retries, 1)
        self.assertIn("selected id 1", gui._last_action)
        self.assertIn("harvested id 3", gui._last_action)
        self.assertIn("distance to selected", gui._last_action)
        self.assertIn("reason:", gui._last_action)
        # Before the cooldown no new press goes out.
        gui._update_gathering(tick)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        # The harvested id stays wrong: after the 4 s cooldown press again.
        gui._gather_wrong_next_at = time.monotonic() - (
            GATHER_WRONG_RETRY_SECONDS + 1.0
        )
        gui._update_gathering(tick)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 3)
        self.assertEqual(gui._gather_wrong_retries, 2)
        self.assertEqual(gui._gather_harvested_id, WRONG_NODE["id"])
        self.assertIn("harvested id 3", gui._last_action)
        self.assertIn("selected id 1", gui._last_action)

    def test_selected_harvest_start_stops_wrong_node_retries(self) -> None:
        gui = make_gui()
        target = dict(TARGET, amount=8)
        wrong = dict(WRONG_NODE, amount=5)
        gui._latest_snapshot = snapshot([target, wrong])
        gui._begin_gathering(gui._latest_snapshot, target)
        gui._update_gathering(snapshot([target]))
        gui._gather_wrong_next_at = time.monotonic() - 1.0
        gui._update_gathering(snapshot([target]))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 3)
        self.assertEqual(gui._gather_wrong_retries, 2)
        # The selected target now loses charges: its harvest started.
        gui._gather_wrong_next_at = time.monotonic() - 1.0
        tick = snapshot(
            [dict(target, amount=4)],
            inventory=[{"itemId": 100, "amount": 4}],
        )
        gui._update_gathering(tick)
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertTrue(gui._gather_selected_started)
        self.assertEqual(gui._gather_harvested_id, target["id"])
        self.assertEqual(gui._gather_wrong_retries, 0)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 3)
        self.assertIn("selected id 1", gui._last_action)
        self.assertIn("harvested id 1", gui._last_action)
        self.assertIn("started True", gui._last_action)
        # A later tick with no new charge drop does not press again.
        gui._update_gathering(tick)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 3)


class GatherKeepGoingTests(unittest.TestCase):
    def test_six_charge_node_drains_fully(self) -> None:
        gui = make_gui()
        node = dict(TARGET, amount=6)
        gui._latest_snapshot = snapshot([node])
        gui._begin_gathering(gui._latest_snapshot, node)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._gather_amount, 6)
        # The first press takes 4 charges. The node still lists 2, so the
        # gather must not end.
        gui._update_gathering(
            snapshot([dict(node, amount=2)], inventory=[{"itemId": 100, "amount": 4}])
        )
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_amount, 2)
        self.assertEqual(gui._gather_presses, 1)
        # No charge leaves the node for a while: press again.
        old = time.monotonic() - (GATHER_RETRY_SECONDS + 1.0)
        gui._gather_last_press_at = old
        gui._gather_last_progress_at = old
        gui._update_gathering(
            snapshot([dict(node, amount=2)], inventory=[{"itemId": 100, "amount": 4}])
        )
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._auto_move_phase, "gathering")
        # The second press empties the node: it leaves the feed.
        gui._update_gathering(
            snapshot([], inventory=[{"itemId": 100, "amount": 6}])
        )
        self.assertEqual(gui._auto_move_phase, "post_gather")

    def test_neighbour_gone_target_with_charges_keeps_gathering(self) -> None:
        gui = make_gui()
        node = dict(TARGET, amount=4)
        neighbour = dict(NEIGHBOUR, amount=2)
        gui._latest_snapshot = snapshot([node, neighbour])
        gui._begin_gathering(gui._latest_snapshot, node)
        # Someone else mined the neighbour. The target still has 4 charges, so
        # the gather goes on and the key is pressed again.
        gui._update_gathering(snapshot([node]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)

    def test_a_started_node_is_finished_at_the_charge_limit(self) -> None:
        gui = make_gui()
        # The pick skips nodes at 4 charges or less, but a gather that already
        # started must finish its node.
        gui._min_node_amount = SimpleNamespace(get=lambda: 4)
        node = dict(TARGET, amount=4)
        gui._latest_snapshot = snapshot([node])
        gui._begin_gathering(gui._latest_snapshot, node)
        self.assertEqual(gui._auto_move_phase, "gathering")
        gui._update_gathering(
            snapshot([node], inventory=[{"itemId": 100, "amount": 1}])
        )
        self.assertEqual(gui._auto_move_phase, "gathering")
        gui._update_gathering(
            snapshot([dict(node, amount=0)], inventory=[{"itemId": 100, "amount": 4}])
        )
        self.assertEqual(gui._auto_move_phase, "post_gather")

    def test_press_on_a_wrong_node_does_not_count_as_progress(self) -> None:
        gui = make_gui()
        node = dict(TARGET, amount=6)
        wrong = {"id": 3, "type": "log", "tier": 5, "x": 12.0, "y": 10.0, "amount": 5}
        gui._latest_snapshot = snapshot([node, wrong])
        gui._begin_gathering(gui._latest_snapshot, node)
        # The inventory grows, but the target keeps its 6 charges: the press
        # went to the neighbour, so it is not progress on the target.
        gui._update_gathering(
            snapshot(
                [node, dict(wrong, amount=1)],
                inventory=[{"itemId": 100, "amount": 4}],
            )
        )
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_amount, 6)
        self.assertEqual(gui._gather_dry_presses, 1)
        old = time.monotonic() - (GATHER_RETRY_SECONDS + 1.0)
        gui._gather_last_press_at = old
        gui._gather_last_progress_at = old
        gui._update_gathering(
            snapshot(
                [node, dict(wrong, amount=1)],
                inventory=[{"itemId": 100, "amount": 4}],
            )
        )
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._gather_presses, 2)
        self.assertEqual(gui._auto_move_phase, "gathering")

    def test_limit_stops_a_node_that_keeps_its_charges(self) -> None:
        gui = make_gui()
        node = dict(TARGET, amount=3)
        gui._latest_snapshot = snapshot([node])
        gui._begin_gathering(gui._latest_snapshot, node)
        for _ in range(GATHER_MAX_DRY_PRESSES + 1):
            old = time.monotonic() - (GATHER_RETRY_SECONDS + 1.0)
            gui._gather_last_press_at = old
            gui._gather_last_progress_at = old
            gui._update_gathering(snapshot([node]))
            if gui._auto_move_phase != "gathering":
                break
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), GATHER_MAX_DRY_PRESSES)
        self.assertIn("3 charges left", gui._status_override or "")
        self.assertIn("log T5", gui._status_override or "")


class ArrivalGatherOrderTests(unittest.TestCase):
    def test_arrival_starts_the_gather(self) -> None:
        gui = make_gui()
        gui._walkable_grid = [[True] * 200 for _ in range(200)]
        gui._grid_zone_key = (None, None, False)
        end = walk_to_target(gui, TARGET, (30.0, 30.0))
        distance = math.hypot(end[0] - TARGET["x"], end[1] - TARGET["y"])
        self.assertLessEqual(distance, gui._gather_reach())
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._gather_target["id"], TARGET["id"])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertIn("Gathering", gui._status_override or "")
        self.assertIn("log T5", gui._status_override or "")

    def test_route_does_not_pick_the_next_node_while_gathering(self) -> None:
        gui = make_gui()
        nodes = [TARGET, NEIGHBOUR, FAR_NODE]
        gui._latest_snapshot = snapshot(nodes)
        gui._begin_gathering(gui._latest_snapshot, TARGET)
        gui._update_resource_path(snapshot(nodes))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertIsNone(gui._prepath_target)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_gather_runs_to_its_end_before_the_next_node(self) -> None:
        gui = make_gui()
        nodes = [TARGET, NEIGHBOUR, FAR_NODE]
        gui._latest_snapshot = snapshot(nodes)
        gui._begin_gathering(gui._latest_snapshot, TARGET)
        gui._update_resource_path(snapshot(nodes))
        self.assertEqual(gui._auto_move_phase, "gathering")
        # The node ends here. Only then may the next node be picked.
        gui._update_resource_path(snapshot([FAR_NODE]))
        self.assertEqual(gui._auto_move_phase, "post_gather")
        gui._remount_deadline = time.monotonic() - 1.0
        gui._update_resource_path(snapshot([FAR_NODE]))
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertEqual(gui._target_resource["id"], FAR_NODE["id"])

    def test_empty_node_at_arrival_is_skipped_with_a_log_line(self) -> None:
        gui = make_gui()
        node = dict(TARGET, amount=0)
        gui._latest_snapshot = snapshot([node, FAR_NODE])
        gui._begin_gathering(gui._latest_snapshot, node)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertIsNone(gui._gather_target)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        self.assertIn("no charges left", gui._status_override or "")
        self.assertIn("log T5", gui._status_override or "")


class CombatPauseTests(unittest.TestCase):
    def test_travel_does_not_move_while_attacked(self) -> None:
        gui = make_gui()
        gui._active_dirs = ["right"]
        gui._path_arrived = False
        gui._path_unreachable = False
        self.assertTrue(gui._update_combat_pause(snapshot([], under_attack=True)))
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        self.assertEqual(gui._virtual_gamepad.count("release"), 1)

    def test_travel_starts_again_when_the_fight_ends(self) -> None:
        gui = make_gui()
        gui._active_dirs = ["right"]
        gui._path_arrived = False
        gui._path_unreachable = False
        gui._update_combat_pause(snapshot([], under_attack=True))
        self.assertFalse(gui._update_combat_pause(snapshot([], under_attack=False)))
        self.assertFalse(gui._combat_pause_active)
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 1)
        self.assertEqual(gui._virtual_gamepad.calls[-1][1], ("right",))

    def test_combat_does_not_skip_the_target(self) -> None:
        gui = make_gui()
        gui._progress_target_id = 1
        gui._last_progress_position = (10.0, 10.0)
        gui._last_progress_at = time.monotonic() - 10.0
        gui._update_combat_pause(snapshot([TARGET], under_attack=True))
        self.assertIsNone(gui._progress_target_id)
        self.assertIsNone(gui._last_progress_at)

    def test_gather_presses_again_after_combat(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        gui._update_combat_pause(snapshot([TARGET, NEIGHBOUR], under_attack=True))
        self.assertTrue(gui._gather_resume_needed)
        # The game dropped the harvest during the fight; the node still stands.
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR]))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        gui._update_combat_pause(snapshot([TARGET, NEIGHBOUR], under_attack=False))
        gui._update_gathering(snapshot([TARGET, NEIGHBOUR]))
        self.assertEqual(gui._auto_move_phase, "gathering")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertFalse(gui._gather_resume_needed)

    def test_gather_ends_normally_after_combat(self) -> None:
        gui = make_gui()
        gui._begin_gathering(snapshot([TARGET, NEIGHBOUR]), TARGET)
        gui._update_combat_pause(snapshot([TARGET, NEIGHBOUR], under_attack=True))
        gui._update_combat_pause(snapshot([TARGET, NEIGHBOUR], under_attack=False))
        gui._update_gathering(snapshot([]))
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertFalse(gui._gather_resume_needed)


if __name__ == "__main__":
    unittest.main()

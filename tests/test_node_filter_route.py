"""Headless tests for the route target and the node filter.

These tests do not open a Tk window. They build a ``RadarGui`` without
``__init__`` and drive the gather and travel steps with fake snapshots.
"""

import time
import unittest
from types import SimpleNamespace

from test_gather_flow import make_gui, snapshot


def node(
    node_id,
    x,
    y=0.0,
    *,
    tier=5,
    amount=8,
    node_type="log",
):
    """Return a candidate node like the ones the radar snapshot holds."""
    data = {
        "id": node_id,
        "type": node_type,
        "x": float(x),
        "y": float(y),
        "tier": tier,
    }
    if amount is not None:
        data["amount"] = amount
    return data


class FinishedNodeRouteTests(unittest.TestCase):
    def test_a_finished_node_is_not_routed_to_and_the_next_node_is_picked(self) -> None:
        gui = make_gui()
        gathered = node(1, 10.0, 10.0, amount=5)
        next_node = node(2, 40.0, 10.0, amount=8)
        data = snapshot([gathered, next_node], player=(10.0, 10.0))
        gui._latest_snapshot = data
        gui._begin_gathering(data, gathered)
        self.assertEqual(gui._auto_move_phase, "gathering")
        # Our gather takes the node to 0 charges, so it leaves the filter.
        empty = snapshot(
            [dict(gathered, amount=0), next_node], player=(10.0, 10.0)
        )
        gui._update_resource_path(empty)
        self.assertEqual(gui._auto_move_phase, "post_gather")
        # The old target and route are gone at once, not kept until later.
        self.assertIsNone(gui._target_resource)
        self.assertIsNone(gui._selected_resource_id)
        self.assertIsNone(gui._gather_target)
        self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._active_dirs, [])
        # After the short post-gather step the next allowed node is picked.
        gui._remount_deadline = time.monotonic() - 1.0
        gui._update_resource_path(empty)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertIsNotNone(gui._target_resource)
        self.assertEqual(gui._target_resource["id"], 2)
        self.assertTrue(gui._waypoints)


class HiddenTargetFilterTests(unittest.TestCase):
    def test_a_target_hidden_by_the_tier_filter_is_dropped_and_replaced(self) -> None:
        gui = make_gui()
        tier_vars = {
            5: SimpleNamespace(get=lambda: True),
            7: SimpleNamespace(get=lambda: True),
        }
        gui._tier_vars = {"log": tier_vars}
        hidden = node(1, 10.0, 10.0, tier=5)
        allowed = node(2, 40.0, 10.0, tier=7)
        data = snapshot([hidden, allowed], player=(0.0, 0.0))
        gui._latest_snapshot = data
        gui._update_resource_path(data)
        self.assertEqual(gui._target_resource["id"], 1)
        # Untick tier 5: the current target no longer matches the filter.
        tier_vars[5].get = lambda: False
        gui._update_resource_path(data)
        self.assertIsNotNone(gui._target_resource)
        self.assertEqual(gui._target_resource["id"], 2)
        self.assertIsNone(gui._selected_resource_id)

    def test_a_target_hidden_by_the_type_filter_is_dropped_and_replaced(self) -> None:
        gui = make_gui()
        gui._resource_filter = SimpleNamespace(get=lambda: "log")
        hidden = node(1, 10.0, 10.0, node_type="log")
        allowed = node(2, 40.0, 10.0, node_type="ore")
        data = snapshot([hidden, allowed], player=(0.0, 0.0))
        gui._latest_snapshot = data
        gui._update_resource_path(data)
        self.assertEqual(gui._target_resource["id"], 1)
        gui._resource_filter = SimpleNamespace(get=lambda: "ore")
        gui._update_resource_path(data)
        self.assertIsNotNone(gui._target_resource)
        self.assertEqual(gui._target_resource["id"], 2)

    def test_a_hidden_target_with_no_replacement_clears_the_route(self) -> None:
        gui = make_gui()
        gui._resource_filter = SimpleNamespace(get=lambda: "log")
        hidden = node(1, 10.0, 10.0, node_type="log")
        data = snapshot([hidden], player=(0.0, 0.0))
        gui._latest_snapshot = data
        gui._update_resource_path(data)
        self.assertEqual(gui._target_resource["id"], 1)
        self.assertTrue(gui._route_direct or gui._waypoints)
        gui._resource_filter = SimpleNamespace(get=lambda: "ore")
        gui._update_resource_path(data)
        self.assertIsNone(gui._target_resource)
        self.assertIsNone(gui._selected_resource_id)
        self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._active_dirs, [])

    def test_a_gather_target_hidden_by_a_filter_is_dropped_and_replaced(self) -> None:
        gui = make_gui()
        gathered = node(1, 10.0, 10.0, tier=5)
        next_node = node(2, 40.0, 10.0, tier=7)
        data = snapshot([gathered, next_node], player=(10.0, 10.0))
        gui._latest_snapshot = data
        gui._begin_gathering(data, gathered)
        gui._tier_vars = {
            "log": {
                5: SimpleNamespace(get=lambda: False),
                7: SimpleNamespace(get=lambda: True),
            }
        }
        gui._update_resource_path(data)
        self.assertIsNone(gui._gather_target)
        self.assertEqual(gui._auto_move_phase, "travel")
        self.assertIsNotNone(gui._target_resource)
        self.assertEqual(gui._target_resource["id"], 2)


class MinAmountRouteTests(unittest.TestCase):
    def test_a_node_below_min_node_amount_is_never_routed_to(self) -> None:
        gui = make_gui()
        gui._min_node_amount = SimpleNamespace(get=lambda: 4)
        low = node(1, 10.0, 10.0, amount=4)
        full = node(2, 40.0, 10.0, amount=8)
        data = snapshot([low, full], player=(0.0, 0.0))
        gui._latest_snapshot = data
        gui._update_resource_path(data)
        self.assertEqual(gui._target_resource["id"], 2)
        # A stored route to the low node is dropped and the next one is used.
        gui._selected_resource_id = 1
        gui._target_resource = dict(low)
        gui._waypoints = [(1, 1)]
        gui._path_goal_grid = (1, 1)
        gui._update_resource_path(data)
        self.assertEqual(gui._target_resource["id"], 2)
        # With only the low node in view, no route is drawn or kept.
        only_low = snapshot([dict(low, amount=4)], player=(0.0, 0.0))
        gui._update_resource_path(only_low)
        self.assertIsNone(gui._target_resource)
        self.assertIsNone(gui._selected_resource_id)
        self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._active_dirs, [])


class SharedNodeFilterTests(unittest.TestCase):
    def _visible_resources(self, gui, data):
        gui._show_resources = SimpleNamespace(get=lambda: True)
        gui._show_mobs = SimpleNamespace(get=lambda: False)
        gui._show_players = SimpleNamespace(get=lambda: False)
        gui._show_chests = SimpleNamespace(get=lambda: False)
        gui._show_objects = SimpleNamespace(get=lambda: False)
        gui._display_tier_vars = {}
        gui._display_enchant_vars = {}
        return gui._visible_markers(data)["resources"]

    def test_the_visible_list_and_the_route_pick_use_the_same_filter(self) -> None:
        gui = make_gui()
        gui._resource_filter = SimpleNamespace(get=lambda: "log")
        gui._tier_vars = {
            "log": {
                5: SimpleNamespace(get=lambda: True),
                7: SimpleNamespace(get=lambda: False),
            }
        }
        gui._enchant_vars = {}
        gui._min_node_amount = SimpleNamespace(get=lambda: 4)
        allowed = node(1, 10.0, 10.0, tier=5, amount=8, node_type="log")
        wrong_type = node(2, 5.0, 10.0, tier=5, amount=8, node_type="ore")
        wrong_tier = node(3, 6.0, 10.0, tier=7, amount=8, node_type="log")
        low = node(4, 7.0, 10.0, tier=5, amount=4, node_type="log")
        data = snapshot(
            [allowed, wrong_type, wrong_tier, low], player=(0.0, 0.0)
        )
        visible = self._visible_resources(gui, data)
        picked = gui._select_target_resource(data, 0.0, 0.0)
        self.assertEqual([item["id"] for item in visible], [1])
        self.assertIsNotNone(picked)
        self.assertEqual(picked["id"], 1)
        filtered = gui._filtered_node_resources(data)
        self.assertEqual([item["id"] for item in filtered], [1])


if __name__ == "__main__":
    unittest.main()

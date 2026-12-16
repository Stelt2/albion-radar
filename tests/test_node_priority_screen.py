"""Headless tests for the node priority field and the pick that uses it.

These tests do not open a Tk window. They build a ``RadarGui`` without
``__init__`` and use fake variables and a temporary settings file.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ass_radar.relay.gui import RadarGui
from ass_radar.relay.settings import load_settings, save_settings


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value

    def set(self, value) -> None:
        self._value = value


def make_gui(order_text: str = "", prefer_higher_tier: bool = False) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._node_order_var = FakeVar(order_text)
    gui._prefer_higher_tier = FakeVar(prefer_higher_tier)
    gui._tier_vars = {}
    gui._enchant_vars = {}
    gui._resource_filter = FakeVar("all")
    gui._unreachable_ids = {}
    gui._min_node_amount = FakeVar(4)
    gui._no_route_ids = set()
    gui._selected_resource_id = None
    gui._target_resource = None
    gui.set_status = lambda *_args, **_kwargs: None
    return gui


def node(node_id, node_type, x, y=0.0, tier=1):
    return {"id": node_id, "type": node_type, "x": float(x), "y": float(y), "tier": tier}


class NodeOrderScreenTests(unittest.TestCase):
    def test_saved_order_is_shown_and_read_back(self) -> None:
        gui = make_gui()
        gui._apply_node_order_settings({"node_order": ["rock", "log"]})
        self.assertEqual(gui._node_order_var.get(), "rock, log")
        self.assertEqual(gui._node_order(), ["rock", "log"])

    def test_bad_saved_value_falls_back_to_nearest(self) -> None:
        gui = make_gui("rock, log")
        for data in (
            {"node_order": 5},
            {"node_order": ["gold"]},
            {"node_order": None},
            None,
            "bad",
            [1, 2],
        ):
            with self.subTest(data=data):
                gui._apply_node_order_settings(data)
                self.assertEqual(gui._node_order_var.get(), "")
                self.assertEqual(gui._node_order(), [])

    def test_typed_bad_names_are_cleaned_and_saved(self) -> None:
        gui = make_gui(" GOLD , ROCK , log, rock ")
        self.assertEqual(gui._node_order(), ["rock", "log"])
        with patch.object(gui, "_schedule_settings_save") as save:
            gui._on_node_order_changed()
        self.assertEqual(gui._node_order_var.get(), "rock, log")
        save.assert_called_once_with()

    def test_setting_round_trips_through_the_settings_file(self) -> None:
        gui = make_gui("ore, hide")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertTrue(save_settings({"node_order": gui._node_order()}, path))
            other = make_gui()
            other._apply_node_order_settings(load_settings(path))
        self.assertEqual(other._node_order_var.get(), "ore, hide")


class NodePickTests(unittest.TestCase):
    def test_the_order_wins_over_the_distance(self) -> None:
        near_log = node(2, "log", 1.0)
        far_rock = node(1, "rock", 50.0)
        resources = {"resources": [near_log, far_rock]}

        gui = make_gui("rock, log")
        self.assertEqual(gui._select_next_resource(resources, 0.0, 0.0, set())["id"], 1)

        gui = make_gui("log, rock")
        self.assertEqual(gui._select_next_resource(resources, 0.0, 0.0, set())["id"], 2)

    def test_an_empty_order_keeps_the_nearest_rule(self) -> None:
        near_log = node(2, "log", 1.0)
        far_rock = node(1, "rock", 50.0)
        gui = make_gui("")
        self.assertEqual(
            gui._select_next_resource({"resources": [far_rock, near_log]}, 0.0, 0.0, set())[
                "id"
            ],
            2,
        )

    def test_excluded_nodes_are_not_picked(self) -> None:
        near_log = node(2, "log", 1.0)
        far_rock = node(1, "rock", 50.0)
        gui = make_gui("rock, log")
        picked = gui._select_next_resource(
            {"resources": [near_log, far_rock]}, 0.0, 0.0, {1}
        )
        self.assertEqual(picked["id"], 2)

    def test_the_tier_choice_filters_before_the_pick(self) -> None:
        near_low_log = node(3, "log", 1.0, tier=5)
        far_high_log = node(4, "log", 40.0, tier=7)
        gui = make_gui("log")
        gui._tier_vars = {"log": {7: FakeVar(True), 5: FakeVar(False)}}
        picked = gui._select_next_resource(
            {"resources": [near_low_log, far_high_log]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 4)

    def test_no_allowed_node_gives_none(self) -> None:
        gui = make_gui("log")
        self.assertIsNone(gui._select_next_resource({"resources": []}, 0.0, 0.0, set()))

    def test_the_live_pick_uses_the_order(self) -> None:
        near_log = node(2, "log", 1.0)
        far_rock = node(1, "rock", 50.0)
        gui = make_gui("rock, log")
        picked = gui._select_target_resource(
            {"resources": [near_log, far_rock]}, 0.0, 0.0
        )
        self.assertEqual(picked["id"], 1)

    def test_the_live_pick_prefers_the_higher_tier(self) -> None:
        near_t7 = node(1, "log", 2.0, tier=7)
        far_t8 = node(2, "log", 40.0, tier=8)
        gui = make_gui("log", prefer_higher_tier=True)
        picked = gui._select_target_resource(
            {"resources": [near_t7, far_t8]}, 0.0, 0.0
        )
        self.assertEqual(picked["id"], 2)


class PreferHigherTierPickTests(unittest.TestCase):
    def test_the_far_high_tier_wins_when_on(self) -> None:
        near_t7 = node(1, "log", 2.0, tier=7)
        far_t8 = node(2, "log", 40.0, tier=8)
        gui = make_gui("log", prefer_higher_tier=True)
        picked = gui._select_next_resource(
            {"resources": [near_t7, far_t8]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)

    def test_the_near_low_tier_wins_when_off(self) -> None:
        near_t7 = node(1, "log", 2.0, tier=7)
        far_t8 = node(2, "log", 40.0, tier=8)
        gui = make_gui("log", prefer_higher_tier=False)
        picked = gui._select_next_resource(
            {"resources": [near_t7, far_t8]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 1)

    def test_the_type_order_wins_over_the_tier(self) -> None:
        near_ore_t8 = node(1, "ore", 2.0, tier=8)
        far_log_t7 = node(2, "log", 30.0, tier=7)
        gui = make_gui("log, ore", prefer_higher_tier=True)
        picked = gui._select_next_resource(
            {"resources": [near_ore_t8, far_log_t7]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)

    def test_a_high_tier_that_is_not_ticked_is_skipped(self) -> None:
        near_t7 = node(1, "log", 2.0, tier=7)
        far_t8 = node(2, "log", 40.0, tier=8)
        gui = make_gui("log", prefer_higher_tier=True)
        gui._tier_vars = {"log": {7: FakeVar(True), 8: FakeVar(False)}}
        picked = gui._select_next_resource(
            {"resources": [near_t7, far_t8]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 1)

    def test_the_switch_change_is_saved(self) -> None:
        gui = make_gui("log")
        with patch.object(gui, "_on_path_option_changed") as changed:
            with patch.object(gui, "_schedule_settings_save") as save:
                gui._on_prefer_higher_tier_changed()
        changed.assert_called_once_with()
        save.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

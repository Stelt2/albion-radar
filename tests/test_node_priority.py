"""Headless tests for the node type priority order.

These tests do not open a Tk window, do not use the network and do not need the
game. The settings tests use a temporary file only.
"""

import tempfile
import unittest
from pathlib import Path

from ass_radar.relay.node_priority import (
    DEFAULT_NODE_ORDER,
    NODE_ORDER_SETTING,
    NODE_TYPES,
    PREFER_HIGHER_TIER_SETTING,
    node_order_from_settings,
    normalize_node_order,
    pick_node,
    prefer_higher_tier_from_settings,
)
from ass_radar.relay.settings import load_settings, save_settings


def node(node_id, node_type, x, y, tier=1):
    """Return a candidate node like the ones the radar snapshot holds."""
    return {"id": node_id, "type": node_type, "x": float(x), "y": float(y), "tier": tier}


class NodeOrderValueTests(unittest.TestCase):
    def test_a_missing_order_is_today_s_order(self) -> None:
        self.assertEqual(normalize_node_order(None), [])
        self.assertEqual(normalize_node_order([]), [])
        self.assertEqual(list(DEFAULT_NODE_ORDER), [])

    def test_a_bad_name_is_dropped_and_the_rest_is_kept(self) -> None:
        self.assertEqual(
            normalize_node_order(["log", "banana", " ORE ", 7, "log", None]),
            ["log", "ore"],
        )

    def test_a_bad_value_is_today_s_order(self) -> None:
        for value in (None, 5, {"log": 1}, object()):
            self.assertEqual(normalize_node_order(value), [])

    def test_a_string_is_split_on_commas(self) -> None:
        self.assertEqual(normalize_node_order(" rock , log ,"), ["rock", "log"])

    def test_every_real_node_type_is_accepted(self) -> None:
        self.assertEqual(list(normalize_node_order(NODE_TYPES)), list(NODE_TYPES))


class PickNodeTests(unittest.TestCase):
    def test_a_custom_order_is_followed(self) -> None:
        far_rock = node(1, "rock", 50.0, 0.0)
        near_log = node(2, "log", 1.0, 0.0)
        self.assertIs(pick_node([near_log, far_rock], ["rock", "log"]), far_rock)
        self.assertIs(pick_node([near_log, far_rock], ["log", "rock"]), near_log)

    def test_an_unknown_type_goes_last(self) -> None:
        near_other = node(1, "mushroom", 1.0, 0.0)
        far_log = node(2, "log", 40.0, 0.0)
        picked = pick_node([near_other, far_log], ["log"])
        self.assertIs(picked, far_log)

    def test_a_missing_order_falls_back_to_the_nearest_node(self) -> None:
        nearest = node(1, "rock", 2.0, 0.0)
        farther = node(2, "log", 3.0, 0.0)
        self.assertIs(pick_node([farther, nearest], None), nearest)
        self.assertIs(pick_node([farther, nearest], []), nearest)

    def test_the_nearest_node_wins_inside_one_type(self) -> None:
        near = node(1, "log", 2.0, 0.0)
        far = node(2, "log", 9.0, 0.0)
        self.assertIs(pick_node([far, near], ["log", "ore"]), near)

    def test_the_tier_choice_still_wins_within_a_type(self) -> None:
        # The tier choice keeps tier 5 logs only, so the caller passes one log.
        # The priority order puts log first, so that log wins over the nearer ore.
        allowed_log = node(1, "log", 30.0, 0.0, tier=5)
        near_ore = node(2, "ore", 1.0, 0.0, tier=6)
        self.assertIs(pick_node([near_ore, allowed_log], ["log", "ore"]), allowed_log)
        # Inside the chosen type the tier choice alone decides which nodes are
        # in the list, and the nearest of them wins.
        far_log = node(3, "log", 12.0, 0.0, tier=5)
        self.assertIs(pick_node([far_log, allowed_log], ["log"]), far_log)

    def test_the_distance_is_measured_from_the_origin(self) -> None:
        left = node(1, "log", -3.0, 0.0)
        right = node(2, "log", 30.0, 0.0)
        self.assertIs(pick_node([left, right], ["log"], origin=(29.0, 0.0)), right)

    def test_no_candidate_gives_none(self) -> None:
        self.assertIsNone(pick_node([], ["log"]))
        self.assertIsNone(pick_node(None, None))

    def test_a_candidate_without_position_still_works(self) -> None:
        unknown_position = {"id": 1, "type": "log"}
        placed = node(2, "log", 5.0, 5.0)
        self.assertIs(pick_node([unknown_position, placed], ["log"]), placed)


class PreferHigherTierTests(unittest.TestCase):
    def test_the_far_high_tier_wins_when_the_switch_is_on(self) -> None:
        near_t7 = node(1, "log", 2.0, 0.0, tier=7)
        far_t8 = node(2, "log", 40.0, 0.0, tier=8)
        picked = pick_node([near_t7, far_t8], [], prefer_higher_tier=True)
        self.assertIs(picked, far_t8)

    def test_the_near_low_tier_wins_when_the_switch_is_off(self) -> None:
        near_t7 = node(1, "log", 2.0, 0.0, tier=7)
        far_t8 = node(2, "log", 40.0, 0.0, tier=8)
        self.assertIs(pick_node([near_t7, far_t8], []), near_t7)
        self.assertIs(
            pick_node([near_t7, far_t8], [], prefer_higher_tier=False), near_t7
        )

    def test_the_type_order_wins_over_the_tier(self) -> None:
        near_t8 = node(1, "ore", 2.0, 0.0, tier=8)
        far_t7 = node(2, "log", 30.0, 0.0, tier=7)
        picked = pick_node([near_t8, far_t7], ["log", "ore"], prefer_higher_tier=True)
        self.assertIs(picked, far_t7)

    def test_the_nearest_node_wins_inside_one_tier(self) -> None:
        near = node(1, "log", 2.0, 0.0, tier=8)
        far = node(2, "log", 20.0, 0.0, tier=8)
        picked = pick_node([far, near], ["log"], prefer_higher_tier=True)
        self.assertIs(picked, near)

    def test_a_node_without_a_tier_comes_after_a_known_one(self) -> None:
        unknown_tier = {"id": 1, "type": "log", "x": 1.0, "y": 0.0}
        low = node(2, "log", 30.0, 0.0, tier=2)
        picked = pick_node([unknown_tier, low], [], prefer_higher_tier=True)
        self.assertIs(picked, low)

    def test_a_bad_saved_value_falls_back_to_off(self) -> None:
        for value in (None, 0, 5, "yes", [], {}, object()):
            with self.subTest(value=value):
                self.assertIs(
                    prefer_higher_tier_from_settings({PREFER_HIGHER_TIER_SETTING: value}),
                    False,
                )
        self.assertFalse(prefer_higher_tier_from_settings(None))
        self.assertFalse(prefer_higher_tier_from_settings({}))

    def test_the_saved_switch_is_read_back(self) -> None:
        self.assertTrue(
            prefer_higher_tier_from_settings({PREFER_HIGHER_TIER_SETTING: True})
        )
        self.assertFalse(
            prefer_higher_tier_from_settings({PREFER_HIGHER_TIER_SETTING: False})
        )


class NodeOrderSettingsTests(unittest.TestCase):
    def test_a_missing_setting_is_today_s_order(self) -> None:
        self.assertEqual(node_order_from_settings({}), [])
        self.assertEqual(node_order_from_settings(None), [])

    def test_a_saved_order_is_read_back(self) -> None:
        self.assertEqual(
            node_order_from_settings({NODE_ORDER_SETTING: ["rock", "fiber"]}),
            ["rock", "fiber"],
        )

    def test_a_bad_name_in_the_settings_is_dropped(self) -> None:
        self.assertEqual(
            node_order_from_settings({NODE_ORDER_SETTING: ["log", "gold", "ore"]}),
            ["log", "ore"],
        )

    def test_a_bad_settings_file_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            for text in ("{broken", "[1, 2]", ""):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(node_order_from_settings(load_settings(path)), [])

    def test_the_order_saves_with_the_other_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            values = {
                "combat_casting": True,
                NODE_ORDER_SETTING: ["hide", "log"],
            }
            self.assertTrue(save_settings(values, path))
            data = load_settings(path)
            self.assertTrue(data["combat_casting"])
            self.assertEqual(node_order_from_settings(data), ["hide", "log"])


if __name__ == "__main__":
    unittest.main()

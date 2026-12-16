"""Headless tests for the node charge limit of the next-node pick.

These tests do not open a Tk window. They build a ``RadarGui`` without
``__init__`` and use fake variables.
"""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from ass_radar.relay.gui import RadarGui
from ass_radar.relay.node_priority import (
    DEFAULT_MIN_NODE_AMOUNT,
    MIN_NODE_AMOUNT_SETTING,
    min_node_amount_from_settings,
    node_is_skipped_by_amount,
    normalize_min_node_amount,
)
from ass_radar.relay.settings import load_settings, save_settings


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value

    def set(self, value) -> None:
        self._value = value


def make_gui(min_node_amount=DEFAULT_MIN_NODE_AMOUNT) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    # ``set_status`` needs these, so a pick without a node can report it.
    gui._lock = threading.Lock()
    gui._status_override = None
    gui._dirty = False
    gui._node_order_var = FakeVar("")
    gui._prefer_higher_tier = FakeVar(False)
    gui._min_node_amount = FakeVar(min_node_amount)
    gui._tier_vars = {}
    gui._enchant_vars = {}
    gui._resource_filter = FakeVar("all")
    gui._unreachable_ids = {}
    gui._selected_resource_id = None
    gui._target_resource = None
    return gui


def node(node_id, x, amount=None, tier=5, node_type="log"):
    """Return a candidate node; ``amount=None`` leaves the field out."""
    data = {
        "id": node_id,
        "type": node_type,
        "x": float(x),
        "y": 0.0,
        "tier": tier,
    }
    if amount is not None:
        data["amount"] = amount
    return data


class MinNodeAmountValueTests(unittest.TestCase):
    def test_the_default_is_four(self) -> None:
        self.assertEqual(DEFAULT_MIN_NODE_AMOUNT, 4)
        self.assertEqual(normalize_min_node_amount(None), 4)
        self.assertEqual(normalize_min_node_amount("bad"), 4)
        self.assertEqual(normalize_min_node_amount(True), 4)

    def test_the_range_is_clamped(self) -> None:
        self.assertEqual(normalize_min_node_amount(-5), 0)
        self.assertEqual(normalize_min_node_amount(0), 0)
        self.assertEqual(normalize_min_node_amount(12), 12)
        self.assertEqual(normalize_min_node_amount(999), 50)

    def test_the_saved_value_is_read_or_the_default_is_used(self) -> None:
        self.assertEqual(
            min_node_amount_from_settings({MIN_NODE_AMOUNT_SETTING: 9}), 9
        )
        self.assertEqual(min_node_amount_from_settings({}), 4)
        self.assertEqual(min_node_amount_from_settings(None), 4)
        self.assertEqual(
            min_node_amount_from_settings({MIN_NODE_AMOUNT_SETTING: "x"}), 4
        )

    def test_a_node_without_a_charge_count_is_not_skipped(self) -> None:
        self.assertFalse(node_is_skipped_by_amount({}, 4))
        self.assertFalse(node_is_skipped_by_amount({"amount": None}, 4))
        self.assertFalse(node_is_skipped_by_amount({"amount": "many"}, 4))
        self.assertFalse(node_is_skipped_by_amount({"amount": True}, 4))
        self.assertTrue(node_is_skipped_by_amount({"amount": 0}, 0))
        self.assertTrue(node_is_skipped_by_amount({"amount": 4}, 4))
        self.assertFalse(node_is_skipped_by_amount({"amount": 5}, 4))


class MinNodeAmountPickTests(unittest.TestCase):
    def test_a_node_with_four_charges_is_skipped_at_the_default(self) -> None:
        low = node(1, 1.0, amount=4)
        full = node(2, 40.0, amount=5)
        gui = make_gui()
        picked = gui._select_next_resource(
            {"resources": [low, full]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)

    def test_a_node_with_five_charges_is_chosen(self) -> None:
        full = node(2, 40.0, amount=5)
        gui = make_gui()
        picked = gui._select_next_resource(
            {"resources": [full]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)

    def test_a_raised_limit_skips_more(self) -> None:
        nine = node(1, 1.0, amount=9)
        eleven = node(2, 40.0, amount=11)
        gui = make_gui(10)
        picked = gui._select_next_resource(
            {"resources": [nine, eleven]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)

    def test_a_lowered_limit_skips_less(self) -> None:
        two = node(1, 1.0, amount=2)
        three = node(2, 40.0, amount=3)
        gui = make_gui(2)
        picked = gui._select_next_resource(
            {"resources": [two, three]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)
        gui = make_gui(3)
        self.assertIsNone(
            gui._select_next_resource({"resources": [two, three]}, 0.0, 0.0, set())
        )

    def test_zero_skips_only_nodes_with_no_charges(self) -> None:
        empty = node(1, 1.0, amount=0)
        one = node(2, 40.0, amount=1)
        gui = make_gui(0)
        picked = gui._select_next_resource(
            {"resources": [empty, one]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 2)

    def test_a_node_without_an_amount_is_not_skipped(self) -> None:
        unknown = node(1, 1.0)
        full = node(2, 40.0, amount=30)
        gui = make_gui()
        picked = gui._select_next_resource(
            {"resources": [unknown, full]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 1)

    def test_a_bad_amount_is_not_skipped(self) -> None:
        bad = dict(node(1, 1.0), amount="many")
        full = node(2, 40.0, amount=30)
        gui = make_gui()
        picked = gui._select_next_resource(
            {"resources": [bad, full]}, 0.0, 0.0, set()
        )
        self.assertEqual(picked["id"], 1)

    def test_all_nodes_skipped_gives_none_and_says_so(self) -> None:
        gui = make_gui()
        with patch.object(gui, "set_status") as status:
            picked = gui._select_next_resource(
                {"resources": [node(1, 1.0, amount=0), node(2, 4.0, amount=4)]},
                0.0,
                0.0,
                set(),
            )
        self.assertIsNone(picked)
        status.assert_called_once_with("No full enough node in view")

    def test_an_empty_view_says_nothing(self) -> None:
        gui = make_gui()
        with patch.object(gui, "set_status") as status:
            self.assertIsNone(
                gui._select_next_resource({"resources": []}, 0.0, 0.0, set())
            )
        status.assert_not_called()

    def test_a_view_without_allowed_types_says_nothing(self) -> None:
        gui = make_gui()
        gui._resource_filter = FakeVar("ore")
        with patch.object(gui, "set_status") as status:
            picked = gui._select_next_resource(
                {"resources": [node(1, 1.0, amount=2)]}, 0.0, 0.0, set()
            )
        self.assertIsNone(picked)
        status.assert_not_called()


class MinNodeAmountTravelPickTests(unittest.TestCase):
    """The travel pick must never route to a node at or below the limit."""

    def test_the_near_low_node_is_not_routed_to(self) -> None:
        low = node(1, 1.0, amount=4)
        full = node(2, 40.0, amount=5)
        gui = make_gui()
        picked = gui._select_target_resource(
            {"resources": [low, full]}, 0.0, 0.0
        )
        self.assertEqual(picked["id"], 2)

    def test_a_retained_target_that_drops_is_dropped(self) -> None:
        low = node(1, 1.0, amount=4)
        full = node(2, 40.0, amount=9)
        gui = make_gui()
        gui._selected_resource_id = 1
        picked = gui._select_target_resource(
            {"resources": [low, full]}, 0.0, 0.0
        )
        self.assertEqual(picked["id"], 2)
        self.assertEqual(gui._selected_resource_id, None)

    def test_a_retained_target_at_the_limit_is_dropped(self) -> None:
        low = node(1, 1.0, amount=4)
        gui = make_gui()
        gui._selected_resource_id = 1
        self.assertIsNone(
            gui._select_target_resource({"resources": [low]}, 0.0, 0.0)
        )
        self.assertIsNone(gui._selected_resource_id)

    def test_all_nodes_skipped_says_so(self) -> None:
        gui = make_gui()
        self.assertIsNone(
            gui._select_target_resource(
                {"resources": [node(1, 1.0, amount=3)]}, 0.0, 0.0
            )
        )
        self.assertEqual(gui._status_override, "No full enough node in view")

    def test_zero_keeps_every_node_with_a_charge(self) -> None:
        empty = node(1, 1.0, amount=0)
        one = node(2, 40.0, amount=1)
        gui = make_gui(0)
        picked = gui._select_target_resource(
            {"resources": [empty, one]}, 0.0, 0.0
        )
        self.assertEqual(picked["id"], 2)


class MinNodeAmountSettingTests(unittest.TestCase):
    def test_the_saved_value_loads_into_the_box(self) -> None:
        gui = make_gui()
        gui._apply_min_node_amount_settings({MIN_NODE_AMOUNT_SETTING: 12})
        self.assertEqual(gui._min_node_amount.get(), 12)
        gui._apply_min_node_amount_settings({})
        self.assertEqual(gui._min_node_amount.get(), 4)
        gui._apply_min_node_amount_settings({MIN_NODE_AMOUNT_SETTING: 900})
        self.assertEqual(gui._min_node_amount.get(), 50)

    def test_a_missing_variable_uses_the_default(self) -> None:
        gui = make_gui()
        del gui._min_node_amount
        self.assertEqual(gui._min_node_amount_value(), 4)

    def test_a_typed_value_is_clamped_and_saved(self) -> None:
        gui = make_gui(99)
        with patch.object(gui, "_on_path_option_changed") as changed:
            with patch.object(gui, "_schedule_settings_save") as save:
                gui._on_min_node_amount_changed()
        self.assertEqual(gui._min_node_amount.get(), 50)
        changed.assert_called_once_with()
        save.assert_called_once_with()

    def test_the_setting_round_trips_through_the_settings_file(self) -> None:
        gui = make_gui(7)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertTrue(
                save_settings({MIN_NODE_AMOUNT_SETTING: gui._min_node_amount_value()}, path)
            )
            other = make_gui()
            other._apply_min_node_amount_settings(load_settings(path))
        self.assertEqual(other._min_node_amount_value(), 7)


if __name__ == "__main__":
    unittest.main()

"""Headless tests for the overlay wiring in ``RadarGui``.

These tests build a ``RadarGui`` without ``__init__`` and patch ``RadarOverlay``,
so no Tk window opens.
"""

import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ass_radar.relay.gui import RadarGui
from ass_radar.relay.map_alignment import DEFAULT_ZONE_BOUNDS
from ass_radar.relay.overlay import (
    OVERLAY_SIZE_LABELS,
    OverlaySettings,
    pick_alert,
)


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value

    def set(self, value) -> None:
        self._value = value


class FakeRoot:
    def __init__(self) -> None:
        self.destroyed = False

    def destroy(self) -> None:
        self.destroyed = True


class FakeOverlay:
    """Stand-in for ``RadarOverlay``: records the calls the GUI makes."""

    instances: list["FakeOverlay"] = []

    def __init__(self, master, **kwargs) -> None:
        self.master = master
        self.kwargs = kwargs
        self.states: list = []
        self.applied: list = []
        self.started = False
        self.closed = False
        FakeOverlay.instances.append(self)

    def start(self) -> None:
        self.started = True

    def update_state(self, state) -> None:
        self.states.append(state)

    def apply_settings(self, settings) -> None:
        self.applied.append(settings)

    def settings(self) -> OverlaySettings:
        return OverlaySettings(x=40, y=50)

    def close(self) -> None:
        self.closed = True


def make_gui() -> RadarGui:
    """Build a ``RadarGui`` with the overlay fields and no Tk window."""
    gui = RadarGui.__new__(RadarGui)
    gui._root = FakeRoot()
    gui._overlay_enabled = FakeVar(False)
    gui._overlay_size = FakeVar(OVERLAY_SIZE_LABELS["medium"])
    gui._overlay_opacity = FakeVar(85.0)
    gui._overlay_settings = OverlaySettings()
    gui._overlay = None
    gui._overlay_rare_text = ""
    gui._saves = 0
    gui._schedule_settings_save = lambda: setattr(gui, "_saves", gui._saves + 1)
    gui._show_map_background = FakeVar(True)
    gui._show_height_mask = FakeVar(True)
    gui._show_objects = FakeVar(True)
    gui._show_chests = FakeVar(True)
    gui._show_resources = FakeVar(True)
    gui._show_mobs = FakeVar(True)
    gui._show_players = FakeVar(True)
    gui._display_tier_vars = {}
    gui._display_enchant_vars = {}
    gui._waypoints = []
    gui._grid_width = 0
    gui._grid_height = 0
    gui._zoom_var = FakeVar(2.0)
    gui._hx = 1.0
    gui._hy = 2.0
    gui._pan_x = 0.5
    gui._pan_y = -0.5
    gui._player_alert_active = False
    gui._player_alert_shown = -1
    gui._rare_alert_started_at = None
    gui._map_alignment = SimpleNamespace(
        active_bounds=DEFAULT_ZONE_BOUNDS,
        active_zone_id="zone-1",
        active_image=None,
        active_mask_overlay=None,
        active_mask_is_explicit=False,
    )
    return gui


class OverlaySwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        FakeOverlay.instances.clear()

    def test_the_switch_opens_the_overlay(self) -> None:
        gui = make_gui()
        with patch("ass_radar.relay.gui.RadarOverlay", FakeOverlay):
            gui._overlay_enabled.set(True)
            gui._on_overlay_setting_changed()
        self.assertIsInstance(gui._overlay, FakeOverlay)
        self.assertTrue(gui._overlay.started)
        self.assertTrue(gui._overlay.applied[-1].enabled)
        self.assertEqual(gui._saves, 1)

    def test_the_switch_closes_the_overlay(self) -> None:
        gui = make_gui()
        fake = FakeOverlay(gui._root)
        gui._overlay = fake
        gui._overlay_enabled.set(False)
        gui._on_overlay_setting_changed()
        self.assertIsNone(gui._overlay)
        self.assertTrue(fake.closed)
        self.assertEqual(gui._saves, 1)

    def test_on_twice_keeps_one_overlay(self) -> None:
        gui = make_gui()
        with patch("ass_radar.relay.gui.RadarOverlay", FakeOverlay):
            gui._overlay_enabled.set(True)
            gui._on_overlay_setting_changed()
            first = gui._overlay
            gui._on_overlay_setting_changed()
        self.assertIs(gui._overlay, first)
        self.assertEqual(len(FakeOverlay.instances), 1)

    def test_a_new_size_is_applied_to_the_open_overlay(self) -> None:
        gui = make_gui()
        with patch("ass_radar.relay.gui.RadarOverlay", FakeOverlay):
            gui._overlay_enabled.set(True)
            gui._on_overlay_setting_changed()
            gui._overlay_size.set(OVERLAY_SIZE_LABELS["large"])
            gui._overlay_opacity.set(50.0)
            gui._on_overlay_setting_changed()
        applied = gui._overlay.applied[-1]
        self.assertEqual(applied.size, "large")
        self.assertEqual(applied.opacity, 50)
        self.assertEqual(gui._overlay_size.get(), OVERLAY_SIZE_LABELS["large"])

    def test_the_saved_values_load_at_start(self) -> None:
        gui = make_gui()
        gui._apply_overlay_settings(
            {
                "overlay": {
                    "enabled": True,
                    "size": "large",
                    "opacity": 60,
                    "x": 30,
                    "y": 40,
                }
            }
        )
        self.assertTrue(gui._overlay_enabled.get())
        self.assertEqual(gui._overlay_size.get(), OVERLAY_SIZE_LABELS["large"])
        self.assertEqual(gui._overlay_opacity.get(), 60.0)
        self.assertEqual((gui._overlay_settings.x, gui._overlay_settings.y), (30, 40))

    def test_the_overlay_stays_off_without_a_saved_value(self) -> None:
        gui = make_gui()
        gui._apply_overlay_settings({})
        self.assertFalse(gui._overlay_enabled.get())


class OverlayCloseTests(unittest.TestCase):
    def test_app_close_stops_the_overlay(self) -> None:
        gui = make_gui()
        fake = FakeOverlay(gui._root)
        gui._overlay = fake
        gui._save_settings = lambda: None
        gui._release_cast = lambda: None
        gui._virtual_gamepad = None
        gui._auto_move_enabled = True
        RadarGui._close_window(gui)
        self.assertTrue(fake.closed)
        self.assertIsNone(gui._overlay)
        self.assertTrue(gui._root.destroyed)

    def test_closing_the_overlay_turns_the_switch_off(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._overlay_enabled.set(True)
        gui._on_overlay_closed()
        self.assertIsNone(gui._overlay)
        self.assertFalse(gui._overlay_enabled.get())
        self.assertFalse(gui._overlay_settings.enabled)
        self.assertEqual(gui._saves, 1)

    def test_a_moved_overlay_keeps_its_place(self) -> None:
        gui = make_gui()
        gui._on_overlay_moved(12, 34)
        self.assertEqual((gui._overlay_settings.x, gui._overlay_settings.y), (12, 34))
        self.assertEqual(gui._saves, 1)


class OverlayStateTests(unittest.TestCase):
    def test_one_snapshot_feeds_the_map_and_the_alerts(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._player_alert_active = True
        gui._player_alert_shown = 12
        snapshot = {
            "localPlayer": {"x": 1.0, "y": 2.0, "underAttack": True},
            "players": [{"x": 3.0, "y": 4.0}],
            "mobs": [{"x": 5.0, "y": 6.0}],
            "resources": [{"x": 7.0, "y": 8.0}, {"x": 9.0}],
        }
        gui._update_overlay(snapshot)
        state = gui._overlay.states[-1]
        self.assertEqual(state.zone_id, "zone-1")
        self.assertEqual(state.zoom, 2.0)
        self.assertEqual((state.hx, state.hy), (1.5, 1.5))
        self.assertEqual(state.local_player, (1.0, 2.0))
        self.assertTrue(state.under_attack)
        self.assertEqual(state.players, ((3.0, 4.0),))
        self.assertEqual(state.mobs, ((5.0, 6.0),))
        self.assertEqual(state.resources, ((7.0, 8.0),))
        newest = pick_alert(state.alerts)
        self.assertEqual(newest.kind, "attack")
        self.assertIn("12 units", [alert.text for alert in state.alerts])

    def test_no_snapshot_feeds_an_empty_view(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._update_overlay(None)
        state = gui._overlay.states[-1]
        self.assertIsNone(state.local_player)
        self.assertFalse(state.under_attack)
        self.assertEqual(state.players, ())
        self.assertEqual(state.alerts, ())

    def test_a_rare_alert_reaches_the_alert_line(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._overlay_rare_text = "Ancient Enchantress T8"
        gui._rare_alert_started_at = time.monotonic()
        gui._update_overlay({"localPlayer": {}})
        newest = pick_alert(gui._overlay.states[-1].alerts)
        self.assertEqual(newest.kind, "rare")
        self.assertEqual(newest.text, "Ancient Enchantress T8")

    def test_the_switch_off_feeds_nothing(self) -> None:
        gui = make_gui()
        gui._update_overlay({"localPlayer": {"x": 1.0, "y": 2.0}})
        self.assertIsNone(gui._overlay)

    def test_the_route_reaches_the_overlay(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._grid_width = 10
        gui._grid_height = 10
        gui._waypoints = [(1, 1), (2, 2)]
        gui._update_overlay({"localPlayer": {"x": 0.0, "y": 0.0}})
        route = gui._overlay.states[-1].route
        self.assertEqual(len(route), 3)
        self.assertEqual(route[0], (0.0, 0.0))

    def test_no_waypoints_gives_no_route(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._update_overlay({"localPlayer": {"x": 0.0, "y": 0.0}})
        self.assertEqual(gui._overlay.states[-1].route, ())

    def test_a_route_needs_a_player_position(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._grid_width = 10
        gui._grid_height = 10
        gui._waypoints = [(1, 1)]
        gui._update_overlay({"localPlayer": {}})
        self.assertEqual(gui._overlay.states[-1].route, ())

    def test_a_hidden_layer_does_not_reach_the_overlay(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._show_resources.set(False)
        gui._show_players.set(False)
        gui._update_overlay(
            {
                "localPlayer": {},
                "resources": [{"x": 1.0, "y": 2.0}],
                "players": [{"x": 3.0, "y": 4.0}],
            }
        )
        state = gui._overlay.states[-1]
        self.assertEqual(state.resources, ())
        self.assertEqual(state.players, ())

    def test_a_hidden_tier_does_not_reach_the_overlay(self) -> None:
        gui = make_gui()
        gui._overlay = FakeOverlay(gui._root)
        gui._display_tier_vars = {"log": {5: FakeVar(True)}}
        gui._update_overlay(
            {
                "localPlayer": {},
                "resources": [
                    {"x": 1.0, "y": 1.0, "type": "log", "tier": 5},
                    {"x": 2.0, "y": 2.0, "type": "log", "tier": 6},
                ],
            }
        )
        self.assertEqual(gui._overlay.states[-1].resources, ((1.0, 1.0),))

    def test_the_saved_dict_has_the_switch_the_size_and_the_place(self) -> None:
        gui = make_gui()
        gui._overlay_enabled.set(True)
        gui._overlay_size.set(OVERLAY_SIZE_LABELS["small"])
        gui._overlay_opacity.set(45.0)
        gui._overlay = FakeOverlay(gui._root)
        saved = gui._overlay_settings_dict()
        self.assertEqual(
            saved,
            {"enabled": True, "size": "small", "opacity": 45, "x": 40, "y": 50},
        )

    def test_a_bad_opacity_is_saved_as_the_lowest_value(self) -> None:
        gui = make_gui()
        gui._overlay_opacity.set(5.0)
        self.assertEqual(gui._overlay_settings_dict()["opacity"], 30)


if __name__ == "__main__":
    unittest.main()

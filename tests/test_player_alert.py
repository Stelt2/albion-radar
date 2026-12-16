"""Headless tests for the player proximity alert in ``RadarGui``.

These tests build a ``RadarGui`` without ``__init__``, so no Tk window opens.
Fake header widgets record what the alert does.
"""

import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ass_radar.relay.gui import PLAYER_ALERT_RANGE_DEFAULT, RadarGui


def _play_bell(sound, volume, *, bell=None):
    """Fake sound player: count the alert without making a sound."""
    if bell is not None:
        bell()
    return True


class FakeWidget:
    def __init__(self) -> None:
        self.packed = True
        self.config: dict = {}
        self.text: str | None = None

    def configure(self, **kwargs) -> None:
        self.config.update(kwargs)
        if "text" in kwargs:
            self.text = kwargs["text"]

    def itemconfigure(self, _tag, **kwargs) -> None:
        self.config.update(kwargs)

    def pack(self, **_kwargs) -> None:
        self.packed = True

    def pack_forget(self) -> None:
        self.packed = False


class FakeRoot:
    def __init__(self) -> None:
        self.bells = 0

    def bell(self) -> None:
        self.bells += 1


def make_gui(*, enabled: bool = True, alert_range: float = 60.0) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._lock = threading.Lock()
    gui._last_snapshot_received_at = time.monotonic()
    gui._root = FakeRoot()
    gui._player_alert_enabled = SimpleNamespace(get=lambda: enabled)
    gui._player_alert_range = SimpleNamespace(
        get=lambda: alert_range, set=lambda _value: None
    )
    gui._alert_badge = FakeWidget()
    gui._alert_badge.packed = False
    gui._alert_dot = FakeWidget()
    gui._alert_label = FakeWidget()
    gui._header_border = FakeWidget()
    gui._player_alert_active = False
    gui._player_alert_shown = -1
    gui._player_alert_lit = False
    gui._player_alert_last_bell = None
    gui._player_alert_last_blink = 0.0
    return gui


def snapshot(*players: tuple[int, float, float]) -> dict:
    return {
        "localPlayer": {"id": 1, "x": 0.0, "y": 0.0},
        "players": [
            {"id": player_id, "x": x, "y": y} for player_id, x, y in players
        ],
    }


class PlayerAlertTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch("ass_radar.relay.gui.play_alert", side_effect=_play_bell)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_nearest_distance_skips_the_local_player(self) -> None:
        gui = make_gui()
        data = snapshot((1, 0.0, 0.0), (2, 30.0, 40.0), (3, 10.0, 0.0))
        self.assertEqual(gui._nearest_player_distance(data), 10.0)

    def test_nearest_distance_without_players_is_none(self) -> None:
        gui = make_gui()
        self.assertIsNone(gui._nearest_player_distance(snapshot()))

    def test_alert_shows_distance_and_rings_once(self) -> None:
        gui = make_gui()
        data = snapshot((2, 30.0, 40.0))
        gui._update_player_alert(data)
        self.assertTrue(gui._player_alert_active)
        self.assertTrue(gui._alert_badge.packed)
        self.assertEqual(gui._alert_label.text, "PLAYER · 50")
        self.assertEqual(gui._root.bells, 1)
        gui._update_player_alert(data)
        self.assertEqual(gui._root.bells, 1)

    def test_alert_rings_again_after_the_repeat_wait(self) -> None:
        gui = make_gui()
        data = snapshot((2, 0.0, 10.0))
        gui._update_player_alert(data)
        gui._player_alert_last_bell = time.monotonic() - 6.0
        gui._update_player_alert(data)
        self.assertEqual(gui._root.bells, 2)

    def test_player_outside_range_hides_the_alert(self) -> None:
        gui = make_gui(alert_range=20.0)
        gui._update_player_alert(snapshot((2, 0.0, 10.0)))
        self.assertTrue(gui._player_alert_active)
        gui._update_player_alert(snapshot((2, 0.0, 50.0)))
        self.assertFalse(gui._player_alert_active)
        self.assertFalse(gui._alert_badge.packed)

    def test_alert_off_does_nothing(self) -> None:
        gui = make_gui(enabled=False)
        gui._update_player_alert(snapshot((2, 0.0, 10.0)))
        self.assertFalse(gui._player_alert_active)
        self.assertFalse(gui._alert_badge.packed)
        self.assertEqual(gui._root.bells, 0)

    def test_range_falls_back_for_bad_values(self) -> None:
        gui = make_gui(alert_range=float("nan"))
        self.assertEqual(gui._alert_range_value(), PLAYER_ALERT_RANGE_DEFAULT)
        gui = make_gui(alert_range=1.0)
        self.assertEqual(gui._alert_range_value(), 5.0)
        gui = make_gui(alert_range=9999.0)
        self.assertEqual(gui._alert_range_value(), 500.0)


if __name__ == "__main__":
    unittest.main()

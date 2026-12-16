"""Headless tests for the combat casting step in ``RadarGui``.

No Tk window and no gamepad: the tests drive ``_update_casting`` with a fake pad.
"""

import threading
import time
import unittest
from types import SimpleNamespace

from ass_radar.relay.casting import DEFAULT_ROTATION, CastSpec
from ass_radar.relay.gui import RadarGui


class FakeGamepad:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def release(self) -> None:
        self.calls.append(("release",))

    def press_button(self, name: str) -> None:
        self.calls.append(("press", name))

    def release_button(self, name: str) -> None:
        self.calls.append(("release_button", name))

    def set_left_trigger(self, value: int) -> None:
        self.calls.append(("trigger", value))

    def count(self, name: str) -> int:
        return len([call for call in self.calls if call[0] == name])


def make_gui() -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._lock = threading.Lock()
    gui._status_override = None
    gui._dirty = True
    gui._status_var = SimpleNamespace(set=lambda _value: None)
    gui._virtual_gamepad = FakeGamepad()
    gui._last_snapshot_received_at = time.monotonic()
    gui._auto_move_enabled = True
    gui._combat_casting_enabled = SimpleNamespace(get=lambda: True)
    gui._combat_cooldowns = __import__(
        "ass_radar.relay.casting", fromlist=["CooldownTracker"]
    ).CooldownTracker()
    gui._spells = list(DEFAULT_ROTATION)
    gui._cast_spec = None
    gui._cast_release_at = None
    gui._cast_confirmed = False
    gui._next_action_at = 0.0
    return gui


UNDER_ATTACK = {"localPlayer": {"underAttack": True}}


class CombatCastingTests(unittest.TestCase):
    def test_casts_the_first_ready_spell_when_attacked(self) -> None:
        gui = make_gui()
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("press", "x"))
        self.assertIsNotNone(gui._cast_spec)

    def test_does_not_cast_without_attack(self) -> None:
        gui = make_gui()
        gui._update_casting({"localPlayer": {"underAttack": False}})
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)
        self.assertIsNone(gui._cast_spec)

    def test_releases_the_button_after_the_hold(self) -> None:
        gui = make_gui()
        gui._update_casting(UNDER_ATTACK)
        gui._cast_release_at = time.monotonic() - 1.0
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("release_button", "x"))
        self.assertIsNone(gui._cast_spec)

    def test_starts_the_next_spell_after_the_release(self) -> None:
        gui = make_gui()
        gui._update_casting(UNDER_ATTACK)
        gui._cast_release_at = time.monotonic() - 1.0
        gui._update_casting(UNDER_ATTACK)
        gui._next_action_at = 0.0
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("press", "y"))

    def test_cast_time_is_the_wait_until_the_next_cast(self) -> None:
        spec = CastSpec("spell_1", "x", cooldown=8.0, cast_time=1.2)
        gui = make_gui()
        gui._spells = [spec, CastSpec("spell_2", "y", cooldown=12.0)]
        gui._update_casting(UNDER_ATTACK)
        started_at = time.monotonic()
        # The button is a short press, not a 1.2 s hold.
        self.assertLessEqual(gui._cast_release_at - started_at, 0.3)
        self.assertGreaterEqual(gui._next_action_at, started_at + 1.1)
        self.assertIn("next in 1.2 s", gui._status_override or "")
        # The release keeps the wait: no second spell before the cast time.
        gui._cast_release_at = time.monotonic() - 1.0
        gui._update_casting(UNDER_ATTACK)
        self.assertIsNone(gui._cast_spec)
        self.assertGreaterEqual(gui._next_action_at, started_at + 1.1)
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("release_button", "x"))

    def test_confirm_spell_presses_the_button_twice(self) -> None:
        gui = make_gui()
        gui._spells = [CastSpec("spell_1", "x", cooldown=8.0, confirm=True)]
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)
        # The release of the first press must send the confirm press.
        gui._cast_release_at = time.monotonic() - 1.0
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.count("release_button"), 1)
        self.assertEqual(gui._virtual_gamepad.count("press"), 2)
        self.assertIsNotNone(gui._cast_spec)
        # The confirm press is released, and the cast ends.
        gui._cast_release_at = time.monotonic() - 1.0
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.count("release_button"), 2)
        self.assertIsNone(gui._cast_spec)
        # The cooldown starts here, not at the first press.
        self.assertFalse(gui._combat_cooldowns.is_ready("spell_1"))

    def test_spell_without_confirm_presses_the_button_once(self) -> None:
        gui = make_gui()
        gui._spells = [CastSpec("spell_1", "x", cooldown=8.0)]
        gui._update_casting(UNDER_ATTACK)
        gui._cast_release_at = time.monotonic() - 1.0
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)
        self.assertIsNone(gui._cast_spec)
        self.assertFalse(gui._combat_cooldowns.is_ready("spell_1"))

    def test_skips_a_disabled_spell(self) -> None:
        gui = make_gui()
        gui._spells = [
            CastSpec("spell_1", "x", cooldown=8.0, enabled=False),
            CastSpec("spell_2", "y", cooldown=12.0),
        ]
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.calls[-1], ("press", "y"))

    def test_off_switch_stops_casting(self) -> None:
        gui = make_gui()
        gui._combat_casting_enabled = SimpleNamespace(get=lambda: False)
        gui._update_casting(UNDER_ATTACK)
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)


if __name__ == "__main__":
    unittest.main()

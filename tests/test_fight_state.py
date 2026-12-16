"""Headless tests for the fight state and the mount check at the gather end.

These tests do not open a Tk window and do not send gamepad input to Windows.
They build a ``RadarGui`` without ``__init__`` and drive ``_update_fight_state``
through ``_update_combat_pause`` and ``_update_casting``, plus the gather end and
the return-to-dismount path with fake snapshots.
"""

import time
import unittest
from types import SimpleNamespace

from ass_radar.relay.casting import DEFAULT_ROTATION, CooldownTracker
from ass_radar.relay.gui import MOUNT_WALK_PRESS_TRIES, RadarGui

from test_gather_flow import FakeGamepad, make_gui, snapshot


MOB = {"id": 41, "type": "mob:1", "x": 12.0, "y": 10.0, "health": 90.0}
NEXT_MOB = {"id": 42, "type": "mob:1", "x": 14.0, "y": 10.0, "health": 90.0}


class CombatPad(FakeGamepad):
    """A fake pad that also records the spell buttons."""

    def press_button(self, name: str) -> None:
        self.calls.append(("press", name))

    def release_button(self, name: str) -> None:
        self.calls.append(("release_button", name))

    def set_left_trigger(self, value: int) -> None:
        self.calls.append(("trigger", value))


def fight_gui() -> RadarGui:
    gui = make_gui()
    gui._virtual_gamepad = CombatPad()
    gui._player_alert_range = SimpleNamespace(get=lambda: 60.0)
    gui._combat_cooldowns = CooldownTracker()
    gui._spells = list(DEFAULT_ROTATION)
    gui._combat_casting_enabled = SimpleNamespace(get=lambda: True)
    gui._next_action_at = 0.0
    gui._require_mount_to_walk = SimpleNamespace(get=lambda: True)
    gui._combat_pause_active = False
    return gui


def fight_snapshot(
    mobs,
    player=(10.0, 10.0),
    under_attack=True,
    mounted=False,
    health=900.0,
    max_health=1000.0,
):
    data = snapshot(mobs, player=player, under_attack=under_attack)
    data["localPlayer"]["id"] = 7
    data["localPlayer"]["mounted"] = mounted
    data["localPlayer"]["health"] = health
    data["localPlayer"]["maxHealth"] = max_health
    data["mobs"] = list(mobs)
    return data


class FightStateTests(unittest.TestCase):
    def test_flag_clears_when_the_mob_leaves_the_feed(self) -> None:
        gui = fight_gui()
        self.assertTrue(gui._update_combat_pause(fight_snapshot([MOB])))
        self.assertTrue(gui._fight_active)
        self.assertEqual(gui._fight_target_id, MOB["id"])
        # The mob is dead and gone, but the radar keeps the flag set.
        self.assertFalse(gui._update_combat_pause(fight_snapshot([])))
        self.assertFalse(gui._fight_active)
        self.assertFalse(gui._combat_pause_active)
        self.assertIsNone(gui._fight_target_id)

    def test_new_mob_starts_with_a_clean_state_and_no_attack(self) -> None:
        gui = fight_gui()
        gui._update_combat_pause(fight_snapshot([MOB]))
        # The old mob is gone. A new mob is in range and the flag is still set.
        gui._update_combat_pause(fight_snapshot([]))
        gui._update_combat_pause(fight_snapshot([NEXT_MOB]))
        gui._update_casting(fight_snapshot([NEXT_MOB]))
        self.assertEqual(gui._virtual_gamepad.count("press"), 0)
        self.assertFalse(gui._fight_active)
        self.assertIsNone(gui._fight_target_id)
        # No cooldown is left over from the last fight.
        self.assertTrue(gui._combat_cooldowns.is_ready("spell_1"))
        # A new hit starts a clean fight with the new mob as the target.
        gui._update_combat_pause(fight_snapshot([NEXT_MOB], health=700.0))
        self.assertTrue(gui._fight_active)
        self.assertEqual(gui._fight_target_id, NEXT_MOB["id"])
        gui._update_casting(fight_snapshot([NEXT_MOB], health=700.0))
        self.assertEqual(gui._virtual_gamepad.count("press"), 1)


class GatherEndMountTests(unittest.TestCase):
    def test_gather_end_after_a_fight_mounts_before_the_walk(self) -> None:
        gui = fight_gui()
        gui._auto_move_phase = "post_gather"
        gui._remount_deadline = time.monotonic() - 1.0
        gui._combat_ended_at = time.monotonic()
        gui._last_mounted = False
        gui._update_gathering(fight_snapshot([], mounted=False))
        # The gather end waits for the mount, so the walk does not start.
        self.assertEqual(gui._auto_move_phase, "post_gather")
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertIn("mounting before walk", gui._status_override.lower())
        # The mount arrives: the gather end goes back to travel.
        gui._remount_deadline = time.monotonic() - 1.0
        gui._update_gathering(fight_snapshot([], mounted=True))
        self.assertEqual(gui._auto_move_phase, "travel")

    def test_gather_end_does_not_walk_on_foot_after_a_fight(self) -> None:
        gui = fight_gui()
        gui._auto_move_phase = "post_gather"
        gui._remount_deadline = time.monotonic() - 1.0
        gui._combat_ended_at = time.monotonic()
        gui._last_mounted = False
        gui._active_dirs = ["right"]
        gui._update_gathering(fight_snapshot([], mounted=False))
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        self.assertEqual(gui._active_dirs, [])

    def test_return_path_clears_its_state_at_the_end(self) -> None:
        gui = fight_gui()
        gui._last_mounted = False
        gui._mount_returning = True
        gui._mount_lost_position = (10.0, 10.0)
        gui._mount_return_started_at = time.monotonic()
        gui._mount_attempts = 1
        gui._mount_press_at = time.monotonic() - 1.0
        gui._walk_mount_ok = False
        gui._walk_mount_presses = MOUNT_WALK_PRESS_TRIES
        gui._update_mount(fight_snapshot([], mounted=True))
        self.assertFalse(gui._mount_returning)
        self.assertIsNone(gui._mount_lost_position)
        self.assertEqual(gui._mount_attempts, 0)
        self.assertTrue(gui._walk_mount_ok)
        self.assertEqual(gui._walk_mount_presses, 0)
        # The mount check is not blocked by a flag of the old return path.
        gui._last_mounted = True
        gui._auto_move_phase = "travel"
        gui._path_arrived = False
        gui._active_dirs = ["right"]
        self.assertFalse(gui._ensure_mounted_for_walk(fight_snapshot([], mounted=False)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertIn("Mounting before walk", gui._status_override)


if __name__ == "__main__":
    unittest.main()

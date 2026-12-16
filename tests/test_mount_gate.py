"""Headless tests for the mount check that runs before every walk.

These tests do not open a Tk window and do not send gamepad input to Windows.
They build a ``RadarGui`` without ``__init__`` and drive
``_ensure_mounted_for_walk`` and ``_update_mount`` with fake snapshots.
"""

import time
import unittest
from types import SimpleNamespace

from ass_radar.relay.gui import (
    MOUNT_MAX_TRIES,
    MOUNT_WALK_PRESS_TRIES,
    MOUNT_WALK_WAIT_SECONDS,
    RadarGui,
)

from test_gather_flow import make_gui, snapshot


def gate_gui(require_mount: bool = True) -> RadarGui:
    gui = make_gui()
    gui._require_mount_to_walk = SimpleNamespace(get=lambda: require_mount)
    gui._last_mounted = None
    gui._mount_lost_position = None
    gui._mount_returning = False
    gui._mount_return_waypoints = []
    gui._mount_attempts = 0
    gui._mount_press_at = None
    gui._mount_return_started_at = None
    gui._combat_ended_at = None
    gui._walk_mount_ok = True
    gui._walk_mount_presses = 0
    gui._walk_mount_press_at = None
    # A walk about to start: no arrival yet, and the stick would move.
    gui._path_arrived = False
    gui._active_dirs = []
    return gui


def mounted_snapshot(
    mounted: bool,
    player: tuple[float, float] = (10.0, 10.0),
    under_attack: bool = False,
) -> dict:
    data = snapshot([], player=player, under_attack=under_attack)
    data["localPlayer"]["id"] = 7
    data["localPlayer"]["mounted"] = mounted
    return data


class MountGateTests(unittest.TestCase):
    def test_walk_waits_until_mounted_turns_true(self) -> None:
        gui = gate_gui()
        gui._active_dirs = ["right"]
        ready = gui._ensure_mounted_for_walk(mounted_snapshot(False))
        self.assertFalse(ready)
        self.assertEqual(gui._active_dirs, [])
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertIn("Mounting before walk", gui._status_override)
        # The feed now says the character is mounted: the walk may run.
        self.assertTrue(gui._ensure_mounted_for_walk(mounted_snapshot(True)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)

    def test_walk_starts_at_once_when_already_mounted(self) -> None:
        gui = gate_gui()
        gui._active_dirs = ["right"]
        self.assertTrue(gui._ensure_mounted_for_walk(mounted_snapshot(True)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        self.assertEqual(gui._virtual_gamepad.count("release"), 0)
        self.assertEqual(gui._active_dirs, ["right"])
        self.assertIsNone(gui._status_override)

    def test_retry_limit_and_waiting_status(self) -> None:
        gui = gate_gui()
        for _ in range(MOUNT_WALK_PRESS_TRIES):
            gui._walk_mount_press_at = time.monotonic() - 0.01
            self.assertFalse(gui._ensure_mounted_for_walk(mounted_snapshot(False)))
        self.assertIn("try", gui._status_override)
        # The tries are used up: the status says the walk waits, and presses go on.
        gui._walk_mount_press_at = time.monotonic() - 0.01
        self.assertFalse(gui._ensure_mounted_for_walk(mounted_snapshot(False)))
        self.assertEqual(gui._status_override, "Not mounted; waiting")
        self.assertEqual(
            gui._virtual_gamepad.count("bumper"), MOUNT_WALK_PRESS_TRIES + 1
        )
        self.assertGreater(gui._walk_mount_press_at - time.monotonic(), 0.0)

    def test_wait_uses_the_mount_press_timing(self) -> None:
        gui = gate_gui()
        gui._ensure_mounted_for_walk(mounted_snapshot(False))
        self.assertAlmostEqual(
            gui._walk_mount_press_at - time.monotonic(),
            MOUNT_WALK_WAIT_SECONDS,
            delta=0.5,
        )

    def test_no_stick_input_in_the_mount_tick(self) -> None:
        gui = gate_gui()
        gui._active_dirs = ["right"]
        gui._ensure_mounted_for_walk(mounted_snapshot(False))
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        names = [call[0] for call in gui._virtual_gamepad.calls]
        self.assertNotIn("move", names)
        self.assertIn("bumper", names)
        self.assertIn("release", names)

    def test_walk_continues_after_the_mount_arrives(self) -> None:
        gui = gate_gui()
        gui._active_dirs = ["right"]
        gui._ensure_mounted_for_walk(mounted_snapshot(False))
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)
        self.assertTrue(gui._ensure_mounted_for_walk(mounted_snapshot(True)))
        gui._active_dirs = ["right"]
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 1)

    def test_no_double_bumper_press_during_return_path(self) -> None:
        gui = gate_gui()
        gui._update_mount(mounted_snapshot(True))
        # A fight starts and takes the mount.
        gui._update_mount(mounted_snapshot(False, under_attack=True))
        self.assertTrue(gui._mount_returning)
        # The fight ends at the dismount spot: the return path presses once.
        gui._combat_pause_active = False
        gui._combat_ended_at = time.monotonic()
        self.assertTrue(gui._update_mount(mounted_snapshot(False)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        # The new check must not press again while that path runs, and the
        # walk must wait for it instead of moving on foot.
        self.assertFalse(gui._ensure_mounted_for_walk(mounted_snapshot(False)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertTrue(gui._mount_returning)

    def test_return_path_wait_has_no_extra_press(self) -> None:
        gui = gate_gui()
        gui._update_mount(mounted_snapshot(True))
        gui._update_mount(mounted_snapshot(False, under_attack=True))
        gui._combat_pause_active = False
        gui._combat_ended_at = time.monotonic()
        for _ in range(MOUNT_MAX_TRIES):
            gui._mount_press_at = time.monotonic() - 0.01
            gui._update_mount(mounted_snapshot(False))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), MOUNT_MAX_TRIES)
        # A poll inside the last wait must not press the bumper again.
        gui._ensure_mounted_for_walk(mounted_snapshot(False))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), MOUNT_MAX_TRIES)
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)

    def test_setting_off_gives_the_old_behaviour(self) -> None:
        gui = gate_gui(require_mount=False)
        gui._active_dirs = ["right"]
        self.assertTrue(gui._ensure_mounted_for_walk(mounted_snapshot(False)))
        self.assertEqual(gui._virtual_gamepad.calls, [])
        self.assertEqual(gui._active_dirs, ["right"])
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 1)

    def test_no_mount_flag_walks_as_before(self) -> None:
        gui = gate_gui()
        data = snapshot([], player=(10.0, 10.0))
        self.assertTrue(gui._ensure_mounted_for_walk(data))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)

    def test_auto_move_off_does_not_press(self) -> None:
        gui = gate_gui()
        gui._auto_move_enabled = False
        self.assertTrue(gui._ensure_mounted_for_walk(mounted_snapshot(False)))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)


if __name__ == "__main__":
    unittest.main()

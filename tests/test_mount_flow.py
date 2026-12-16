"""Headless tests for the combat dismount and remount flow in ``RadarGui``.

These tests do not open a Tk window and do not send gamepad input to Windows.
They build a ``RadarGui`` without ``__init__`` and drive ``_update_mount`` with
fake snapshots.
"""

import time
import unittest

from ass_radar.relay.gui import MOUNT_MAX_TRIES, MOUNT_WAIT_SECONDS, RadarGui

from test_gather_flow import make_gui, snapshot


def mount_gui() -> RadarGui:
    gui = make_gui()
    gui._last_mounted = None
    gui._mount_lost_position = None
    gui._mount_returning = False
    gui._mount_return_waypoints = []
    gui._mount_attempts = 0
    gui._mount_press_at = None
    gui._mount_return_started_at = None
    gui._combat_ended_at = None
    return gui


def mount_snapshot(
    player=(0.0, 0.0),
    mounted=True,
    under_attack=False,
    players=None,
):
    data = snapshot([], player=player, under_attack=under_attack)
    data["localPlayer"]["id"] = 7
    data["localPlayer"]["mounted"] = mounted
    if players is not None:
        data["players"] = players
    return data


class MountFlowTests(unittest.TestCase):
    def test_dismount_position_is_recorded(self) -> None:
        gui = mount_gui()
        gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=True))
        self.assertIsNone(gui._mount_lost_position)
        gui._update_mount(
            mount_snapshot(player=(12.0, 12.5), mounted=False, under_attack=True)
        )
        self.assertEqual(gui._mount_lost_position, (12.0, 12.5))
        self.assertTrue(gui._mount_returning)
        self.assertEqual(
            gui._status_override, "Dismounted by combat; returning to mount"
        )

    def test_mount_state_is_read_from_the_player_list(self) -> None:
        gui = mount_gui()
        data = mount_snapshot(player=(10.0, 10.0), mounted=True)
        del data["localPlayer"]["mounted"]
        data["players"] = [{"id": 7, "x": 10.0, "y": 10.0, "mounted": False}]
        gui._update_mount(data)
        self.assertEqual(gui._last_mounted, False)

    def test_return_to_mount_path_runs_after_combat(self) -> None:
        gui = mount_gui()
        gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=True))
        gui._update_mount(
            mount_snapshot(player=(10.0, 10.0), mounted=False, under_attack=True)
        )
        # The fight ends and the character was pushed away from the spot.
        gui._combat_pause_active = False
        gui._combat_ended_at = time.monotonic()
        busy = gui._update_mount(mount_snapshot(player=(40.0, 40.0), mounted=False))
        self.assertTrue(busy)
        self.assertTrue(gui._active_dirs)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 0)
        self.assertIn("returning to mount", gui._status_override)

    def test_mount_is_used_again_after_combat(self) -> None:
        gui = mount_gui()
        gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=True))
        gui._update_mount(
            mount_snapshot(player=(10.0, 10.0), mounted=False, under_attack=True)
        )
        # Back at the mount spot, fight over: press the interact key.
        busy = gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=False))
        self.assertTrue(busy)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._virtual_gamepad.calls[-1][0], "bumper")
        # The mount flag arrives: the route resumes.
        busy = gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=True))
        self.assertFalse(busy)
        self.assertIsNone(gui._mount_lost_position)
        self.assertFalse(gui._mount_returning)
        self.assertIn("Mounted", gui._status_override)

    def test_mount_wait_is_reused_between_tries(self) -> None:
        gui = mount_gui()
        gui._mount_lost_position = (10.0, 10.0)
        gui._mount_returning = True
        gui._mount_return_started_at = time.monotonic()
        gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=False))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertGreater(gui._mount_press_at - time.monotonic(), 0.0)
        self.assertAlmostEqual(
            gui._mount_press_at - time.monotonic(), MOUNT_WAIT_SECONDS, delta=0.5
        )
        # A poll inside the wait does not press again, and keeps the wait.
        wait_at = gui._mount_press_at
        gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=False))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 1)
        self.assertEqual(gui._mount_attempts, 1)
        self.assertEqual(gui._mount_press_at, wait_at)
        # After the wait the next try runs.
        gui._mount_press_at = time.monotonic() - 0.01
        gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=False))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), 2)
        self.assertEqual(gui._mount_attempts, 2)

    def test_failed_mount_has_a_limit_and_a_log_line(self) -> None:
        gui = mount_gui()
        gui._mount_lost_position = (10.0, 10.0)
        gui._mount_returning = True
        gui._mount_return_started_at = time.monotonic()
        for _ in range(MOUNT_MAX_TRIES):
            gui._mount_press_at = time.monotonic() - 0.01
            gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=False))
        self.assertEqual(gui._virtual_gamepad.count("bumper"), MOUNT_MAX_TRIES)
        # The next try is refused: the bot logs the reason and walks on foot.
        gui._mount_press_at = time.monotonic() - 0.01
        busy = gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=False))
        self.assertFalse(busy)
        self.assertEqual(gui._virtual_gamepad.count("bumper"), MOUNT_MAX_TRIES)
        self.assertFalse(gui._mount_returning)
        self.assertIsNone(gui._mount_lost_position)
        self.assertIn("Could not mount", gui._status_override)

    def test_character_does_not_move_on_foot_while_returning(self) -> None:
        gui = mount_gui()
        gui._active_dirs = ["right"]
        gui._path_arrived = False
        gui._mount_lost_position = (10.0, 10.0)
        gui._mount_returning = True
        gui._mount_return_started_at = time.monotonic()
        gui._combat_pause_active = True
        busy = gui._update_mount(
            mount_snapshot(player=(0.0, 0.0), mounted=False, under_attack=True)
        )
        self.assertTrue(busy)
        self.assertEqual(gui._active_dirs, [])
        gui._update_virtual_gamepad()
        self.assertEqual(gui._virtual_gamepad.count("move"), 0)

    def test_stick_is_released_before_the_mount_press(self) -> None:
        gui = mount_gui()
        gui._mount_lost_position = (10.0, 10.0)
        gui._mount_returning = True
        gui._mount_return_started_at = time.monotonic()
        gui._active_dirs = ["right"]
        gui._update_mount(mount_snapshot(player=(10.0, 10.0), mounted=False))
        names = [call[0] for call in gui._virtual_gamepad.calls]
        self.assertEqual(names[-1], "bumper")
        self.assertIn("release", names)
        self.assertEqual(gui._active_dirs, [])


if __name__ == "__main__":
    unittest.main()

"""Headless tests for focusing the game when auto move starts."""

import ctypes
import os
import unittest
from unittest.mock import Mock, patch

from ass_radar.relay.gui import RadarGui
from ass_radar.relay.game_launcher import bring_game_to_front


class FakeButton:
    def configure(self, **_kwargs) -> None:
        pass


def make_gui(*, enabled: bool = False) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._auto_move_enabled = enabled
    gui._auto_move_phase = "travel"
    gui._gather_target = None
    gui._remount_deadline = None
    gui._combat_pause_active = False
    gui._defense_resume_node_id = None
    gui._gather_resume_needed = False
    gui._mount_lost = False
    gui._walk_point = None
    gui._auto_move_button = FakeButton()
    gui._virtual_gamepad = object()
    gui._game_process = None
    gui._ensure_virtual_gamepad = Mock(return_value=gui._virtual_gamepad)
    gui._update_virtual_gamepad = Mock()
    gui.set_status = Mock()
    gui._release_cast = Mock()
    gui._clear_fight = Mock()
    gui._clear_defense_flags = Mock()
    gui._clear_prepath = Mock()
    gui._mount_gate_reset = Mock()
    gui._clear_ability_node = Mock()
    gui._log = Mock()
    return gui


class AutoMoveFocusTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows window APIs are required")
    def test_game_window_is_restored_and_focused(self) -> None:
        user32 = Mock()
        kernel32 = Mock()
        user32.IsWindowVisible.return_value = True
        user32.GetWindow.return_value = 0
        user32.SetForegroundWindow.return_value = True
        user32.EnumWindows.side_effect = lambda callback, _parameter: callback(123, 0)
        user32.GetWindowThreadProcessId.side_effect = (
            lambda _window, pid: setattr(
                ctypes.cast(pid, ctypes.POINTER(ctypes.c_ulong)).contents,
                "value",
                456,
            )
        )
        process = Mock(pid=456)

        with patch(
            "ass_radar.relay.game_launcher.ctypes.WinDLL",
            side_effect=(user32, kernel32),
        ):
            focused = bring_game_to_front(process)

        self.assertTrue(focused)
        user32.ShowWindow.assert_called_once_with(123, 9)
        user32.SetForegroundWindow.assert_called_once_with(123)

    def test_starting_auto_move_focuses_game_window(self) -> None:
        gui = make_gui()
        with patch(
            "ass_radar.relay.gui.bring_game_to_front", return_value=True
        ) as focus:
            gui.toggle_auto_move()

        focus.assert_called_once_with(None)
        self.assertTrue(gui._auto_move_enabled)
        gui.set_status.assert_called_once_with("Auto movement active")

    def test_focus_failure_does_not_prevent_auto_move(self) -> None:
        gui = make_gui()
        with patch("ass_radar.relay.gui.bring_game_to_front", return_value=False):
            gui.toggle_auto_move()

        self.assertTrue(gui._auto_move_enabled)
        gui.set_status.assert_called_once_with(
            "Auto movement active; could not focus the game window"
        )

    def test_stopping_auto_move_does_not_focus_game_window(self) -> None:
        gui = make_gui(enabled=True)
        with patch("ass_radar.relay.gui.bring_game_to_front") as focus:
            gui.toggle_auto_move()

        focus.assert_not_called()
        self.assertFalse(gui._auto_move_enabled)


if __name__ == "__main__":
    unittest.main()

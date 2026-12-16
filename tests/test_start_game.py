"""Headless tests for the Start game button in ``RadarGui``.

These tests do not open a Tk window and do not start the game. They build a
``RadarGui`` without ``__init__``, use a fake button and replace
``launch_game``.
"""

import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ass_radar.relay.gui import GAME_START_TIMEOUT_SECONDS, RadarGui


class FakeButton:
    def __init__(self) -> None:
        self.text = "Start game"
        self.state = "normal"

    def configure(self, **kwargs) -> None:
        if "text" in kwargs:
            self.text = kwargs["text"]
        if "state" in kwargs:
            self.state = kwargs["state"]


class FakeProcess:
    def __init__(self, running: bool = True) -> None:
        self.running = running

    def poll(self):
        return None if self.running else 0


def make_gui(path: Path | None = None) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._lock = threading.Lock()
    gui._status_override = None
    gui._dirty = False
    gui._game_path = path
    gui._game_start_button = FakeButton()
    gui._game_starting_at = None
    gui._game_process = None
    gui._last_snapshot_received_at = None
    return gui


LAUNCH = "ass_radar.relay.gui.launch_game"


class StartGameTests(unittest.TestCase):
    def test_one_press_starts_one_launch(self) -> None:
        gui = make_gui()
        with patch(LAUNCH, return_value=(Path("Game.exe"), FakeProcess())) as launch:
            gui.start_game()
        launch.assert_called_once_with(gui._game_path)
        self.assertEqual(gui._game_start_button.state, "disabled")
        self.assertEqual(gui._game_start_button.text, "Starting…")
        self.assertIsNotNone(gui._game_starting_at)
        self.assertEqual(gui._status_override, "Starting game: Game.exe")

    def test_second_press_does_nothing_while_starting(self) -> None:
        gui = make_gui()
        with patch(LAUNCH, return_value=(Path("Game.exe"), FakeProcess())) as launch:
            gui.start_game()
            gui.start_game()
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(
            gui._status_override, "Game is starting; wait for the radar feed"
        )
        self.assertEqual(gui._game_start_button.text, "Starting…")

    def test_button_comes_back_when_the_feed_is_live(self) -> None:
        gui = make_gui()
        with patch(LAUNCH, return_value=(Path("Game.exe"), FakeProcess())):
            gui.start_game()
        gui._last_snapshot_received_at = time.monotonic()
        gui._update_game_start()
        self.assertIsNone(gui._game_starting_at)
        self.assertEqual(gui._game_start_button.text, "Start game")
        self.assertEqual(gui._game_start_button.state, "normal")
        self.assertIn("radar feed is live", gui._status_override)

    def test_button_comes_back_after_the_timeout(self) -> None:
        gui = make_gui()
        with patch(LAUNCH, return_value=(Path("Game.exe"), FakeProcess())):
            gui.start_game()
        gui._game_starting_at = time.monotonic() - (GAME_START_TIMEOUT_SECONDS + 1.0)
        gui._update_game_start()
        self.assertIsNone(gui._game_starting_at)
        self.assertEqual(gui._game_start_button.text, "Start game")
        self.assertEqual(gui._game_start_button.state, "normal")
        self.assertIn("timed out", gui._status_override)

    def test_button_stays_busy_before_the_feed_and_the_timeout(self) -> None:
        gui = make_gui()
        with patch(LAUNCH, return_value=(Path("Game.exe"), FakeProcess())):
            gui.start_game()
        gui._update_game_start()
        self.assertIsNotNone(gui._game_starting_at)
        self.assertEqual(gui._game_start_button.text, "Starting…")
        self.assertEqual(gui._game_start_button.state, "disabled")

    def test_start_while_the_game_is_running_does_nothing(self) -> None:
        gui = make_gui()
        gui._last_snapshot_received_at = time.monotonic()
        with patch(LAUNCH) as launch:
            gui.start_game()
        launch.assert_not_called()
        self.assertEqual(gui._status_override, "Game is already running")
        self.assertEqual(gui._game_start_button.text, "Start game")
        self.assertEqual(gui._game_start_button.state, "normal")

    def test_failed_launch_frees_the_button(self) -> None:
        gui = make_gui()
        with patch(LAUNCH, side_effect=RuntimeError("game client not found")):
            gui.start_game()
        self.assertIsNone(gui._game_starting_at)
        self.assertEqual(gui._game_start_button.text, "Start game")
        self.assertEqual(gui._game_start_button.state, "normal")
        self.assertIn("Could not start the game", gui._status_override)


if __name__ == "__main__":
    unittest.main()

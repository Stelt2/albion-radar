"""Headless tests for the zoom percent label and the Esc stop key.

These tests do not open a Tk window. They build a ``RadarGui`` without
``__init__``, use a fake zoom variable, a fake label and a fake button.
"""

import threading
import unittest
from unittest.mock import patch

from ass_radar.relay.gui import RadarGui, _zoom_percent_text


class FakeVar:
    """Small stand-in for a Tk variable with one write trace."""

    def __init__(self, value: float) -> None:
        self._value = value
        self._callbacks: list = []

    def get(self) -> float:
        return self._value

    def set(self, value: float) -> None:
        self._value = value
        for callback in self._callbacks:
            callback()

    def trace_add(self, _mode: str, callback) -> None:  # noqa: ANN001
        self._callbacks.append(callback)


class FakeLabel:
    def __init__(self) -> None:
        self.text = ""

    def configure(self, **kwargs) -> None:
        if "text" in kwargs:
            self.text = kwargs["text"]


class FakeButton:
    def __init__(self, text: str = "Start auto move") -> None:
        self.text = text

    def configure(self, **kwargs) -> None:
        if "text" in kwargs:
            self.text = kwargs["text"]


class ZoomPercentTests(unittest.TestCase):
    def test_percent_text(self) -> None:
        self.assertEqual(_zoom_percent_text(1.5), "150%")
        self.assertEqual(_zoom_percent_text(1.0), "100%")
        self.assertEqual(_zoom_percent_text(0.1), "10%")
        self.assertEqual(_zoom_percent_text("bad"), "100%")

    def test_label_shows_the_start_value(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        gui._zoom_var = FakeVar(1.5)
        gui._zoom_label = FakeLabel()
        gui._update_zoom_label()
        self.assertEqual(gui._zoom_label.text, "150%")

    def test_label_follows_the_slider(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        gui._zoom_var = FakeVar(1.0)
        gui._zoom_label = FakeLabel()
        gui._zoom_var.trace_add("write", gui._on_zoom_var_changed)
        gui._update_zoom_label()
        self.assertEqual(gui._zoom_label.text, "100%")
        gui._zoom_var.set(1.75)
        self.assertEqual(gui._zoom_label.text, "175%")


class EscapeStopTests(unittest.TestCase):
    def make_gui(self, enabled: bool = True) -> RadarGui:
        gui = RadarGui.__new__(RadarGui)
        gui._lock = threading.Lock()
        gui._status_override = None
        gui._dirty = False
        gui._auto_move_enabled = enabled
        gui._auto_move_phase = "travel"
        gui._gather_target = None
        gui._remount_deadline = None
        gui._combat_pause_active = False
        gui._gather_resume_needed = False
        gui._prepath_target = None
        gui._prepath_waypoints = []
        gui._prepath_goal_grid = None
        gui._prepath_start_grid = None
        gui._auto_move_button = FakeButton("Stop auto move")
        gui._virtual_gamepad = None
        gui._cast_spec = None
        gui._cast_release_at = None
        return gui

    def test_escape_stops_auto_move(self) -> None:
        gui = self.make_gui()
        gui._on_escape_key()
        self.assertFalse(gui._auto_move_enabled)
        self.assertEqual(gui._status_override, "Auto movement stopped")
        self.assertEqual(gui._auto_move_button.text, "Start auto move")

    def test_escape_calls_the_stop_button_path(self) -> None:
        gui = self.make_gui()
        with patch.object(gui, "toggle_auto_move") as toggle:
            gui._on_escape_key()
        toggle.assert_called_once_with()

    def test_escape_does_nothing_when_auto_move_is_off(self) -> None:
        gui = self.make_gui(enabled=False)
        with patch.object(gui, "toggle_auto_move") as toggle:
            gui._on_escape_key()
        toggle.assert_not_called()
        self.assertIsNone(gui._status_override)


if __name__ == "__main__":
    unittest.main()

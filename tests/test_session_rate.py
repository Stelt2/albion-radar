"""Headless tests for the Overview session cards.

These tests do not open a Tk window. They build a ``RadarGui`` without
``__init__`` and use fake text variables.
"""

import unittest
from unittest.mock import patch

from ass_radar.relay.gui import (
    RadarGui,
    _session_rate_text,
    _session_time_text,
)


class FakeVar:
    def __init__(self, value: str = "") -> None:
        self._value = value

    def get(self) -> str:
        return self._value

    def set(self, value) -> None:
        self._value = value


class SessionTimeTextTests(unittest.TestCase):
    def test_seconds_minutes_and_hours(self) -> None:
        self.assertEqual(_session_time_text(0), "0 s")
        self.assertEqual(_session_time_text(42.7), "42 s")
        self.assertEqual(_session_time_text(60), "1 min")
        self.assertEqual(_session_time_text(4320), "1 h 12 min")
        self.assertEqual(_session_time_text(7265), "2 h 1 min")
        self.assertEqual(_session_time_text(-5), "0 s")


class SessionRateTextTests(unittest.TestCase):
    def test_known_count_and_time(self) -> None:
        self.assertEqual(_session_rate_text(37, 7240.0), "18.4 / h")
        self.assertEqual(_session_rate_text(60, 3600.0), "60.0 / h")

    def test_first_minute_shows_a_dash(self) -> None:
        self.assertEqual(_session_rate_text(5, 0.0), "—")
        self.assertEqual(_session_rate_text(5, 59.9), "—")
        self.assertEqual(_session_rate_text(0, 30.0), "—")

    def test_zero_items_after_one_minute_shows_zero(self) -> None:
        self.assertEqual(_session_rate_text(0, 60.0), "0 / h")
        self.assertEqual(_session_rate_text(0, 3600.0), "0 / h")


def make_gui() -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._session_started_at = 0.0
    gui._session_items = 0
    gui._overview_session_var = FakeVar()
    gui._overview_session_count_var = FakeVar()
    gui._overview_rate_var = FakeVar()
    return gui


class SessionCardTests(unittest.TestCase):
    def test_cards_show_time_items_and_rate(self) -> None:
        gui = make_gui()
        gui._session_items = 37
        with patch("ass_radar.relay.gui.time.monotonic", return_value=7240.0):
            gui._update_session_cards()
        self.assertEqual(gui._overview_session_var.get(), "2 h 0 min")
        self.assertEqual(gui._overview_session_count_var.get(), "37")
        self.assertEqual(gui._overview_rate_var.get(), "18.4 / h")

    def test_cards_show_a_dash_before_one_minute(self) -> None:
        gui = make_gui()
        gui._session_items = 12
        with patch("ass_radar.relay.gui.time.monotonic", return_value=30.0):
            gui._update_session_cards()
        self.assertEqual(gui._overview_session_var.get(), "30 s")
        self.assertEqual(gui._overview_session_count_var.get(), "12")
        self.assertEqual(gui._overview_rate_var.get(), "—")

    def test_cards_show_zero_per_hour_with_no_items(self) -> None:
        gui = make_gui()
        with patch("ass_radar.relay.gui.time.monotonic", return_value=600.0):
            gui._update_session_cards()
        self.assertEqual(gui._overview_session_var.get(), "10 min")
        self.assertEqual(gui._overview_session_count_var.get(), "0")
        self.assertEqual(gui._overview_rate_var.get(), "0 / h")

    def test_reset_zeroes_the_count_and_restarts_the_clock(self) -> None:
        gui = make_gui()
        gui._session_items = 350
        gui._session_started_at = 5.0
        with patch("ass_radar.relay.gui.time.monotonic", return_value=900.0):
            gui._reset_session()
        self.assertEqual(gui._session_items, 0)
        self.assertEqual(gui._session_started_at, 900.0)
        self.assertEqual(gui._overview_session_count_var.get(), "0")
        self.assertEqual(gui._overview_session_var.get(), "0 s")
        self.assertEqual(gui._overview_rate_var.get(), "—")


if __name__ == "__main__":
    unittest.main()

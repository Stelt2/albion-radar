"""Headless tests for the alert sound settings in ``RadarGui``.

These tests build a ``RadarGui`` without ``__init__``, so no Tk window opens
and no sound plays. The sound player is replaced by a fake.
"""

import unittest
from unittest.mock import patch

from ass_radar.relay.alert_sound import (
    DEFAULT_SOUND,
    DEFAULT_VOLUME,
    SOUND_LABELS,
    _tone_wav,
    clamp_volume,
    normalize_sound,
)
from ass_radar.relay.gui import RadarGui


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value

    def set(self, value) -> None:
        self._value = value


class FakeRoot:
    def __init__(self) -> None:
        self.bells = 0

    def bell(self) -> None:
        self.bells += 1


def make_gui(*, sound: str = "Bell", volume: float = 60.0, muted: bool = False) -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._root = FakeRoot()
    gui._sound_var = FakeVar(sound)
    gui._sound_volume = FakeVar(volume)
    gui._sound_muted = FakeVar(muted)
    return gui


class SoundValueTests(unittest.TestCase):
    def test_known_values_are_kept(self) -> None:
        self.assertEqual(normalize_sound("high"), "high")
        self.assertEqual(clamp_volume(25), 25)
        self.assertEqual(clamp_volume(60.4), 60)

    def test_bad_values_fall_back(self) -> None:
        self.assertEqual(normalize_sound(None), DEFAULT_SOUND)
        self.assertEqual(normalize_sound("drum"), DEFAULT_SOUND)
        self.assertEqual(normalize_sound(3), DEFAULT_SOUND)
        self.assertEqual(clamp_volume(None), DEFAULT_VOLUME)
        self.assertEqual(clamp_volume("loud"), DEFAULT_VOLUME)
        self.assertEqual(clamp_volume(True), DEFAULT_VOLUME)
        self.assertEqual(clamp_volume(float("nan")), DEFAULT_VOLUME)
        self.assertEqual(clamp_volume(-5), 0)
        self.assertEqual(clamp_volume(500), 100)

    def test_tone_wav_is_made_for_each_choice(self) -> None:
        for sound in SOUND_LABELS:
            with self.subTest(sound=sound):
                data = _tone_wav(sound, 60)
                self.assertIsNotNone(data)
                self.assertGreater(len(data or b""), 44)
        self.assertIsNone(_tone_wav("drum", 60))


class SoundSettingsTests(unittest.TestCase):
    def test_saved_values_load(self) -> None:
        gui = make_gui()
        gui._apply_sound_settings(
            {"sound": "mid", "sound_volume": 35, "sound_muted": True}
        )
        self.assertEqual(gui._sound_var.get(), SOUND_LABELS["mid"])
        self.assertEqual(gui._sound_volume.get(), 35.0)
        self.assertTrue(gui._sound_muted.get())
        self.assertEqual(gui._selected_sound(), "mid")
        self.assertEqual(gui._sound_volume_value(), 35)

    def test_bad_saved_values_fall_back(self) -> None:
        gui = make_gui(sound="High tone", volume=10.0, muted=True)
        gui._apply_sound_settings(
            {"sound": "drum", "sound_volume": "loud", "sound_muted": "yes"}
        )
        self.assertEqual(gui._sound_var.get(), SOUND_LABELS[DEFAULT_SOUND])
        self.assertEqual(gui._sound_volume.get(), float(DEFAULT_VOLUME))
        # A bad mute value keeps the current switch, it does not force a change.
        self.assertTrue(gui._sound_muted.get())

    def test_empty_settings_fall_back(self) -> None:
        gui = make_gui(sound="Low tone", volume=90.0, muted=True)
        gui._apply_sound_settings({})
        self.assertEqual(gui._sound_var.get(), SOUND_LABELS[DEFAULT_SOUND])
        self.assertEqual(gui._sound_volume.get(), float(DEFAULT_VOLUME))
        self.assertTrue(gui._sound_muted.get())


class SoundPlayTests(unittest.TestCase):
    def test_alert_plays_the_chosen_sound_at_the_chosen_volume(self) -> None:
        gui = make_gui(sound="High tone", volume=25.0)
        with patch("ass_radar.relay.gui.play_alert") as play:
            gui._ring_bell()
        play.assert_called_once_with("high", 25, bell=gui._root.bell)

    def test_mute_stops_the_sound_call(self) -> None:
        gui = make_gui(muted=True)
        with patch("ass_radar.relay.gui.play_alert") as play:
            gui._ring_bell()
        play.assert_not_called()
        self.assertEqual(gui._root.bells, 0)

    def test_zero_volume_stops_the_sound_call(self) -> None:
        gui = make_gui(volume=0.0)
        with patch("ass_radar.relay.gui.play_alert") as play:
            gui._ring_bell()
        play.assert_not_called()
        self.assertEqual(gui._root.bells, 0)

    def test_player_alert_uses_the_sound_setting(self) -> None:
        gui = make_gui(muted=True)
        gui._player_alert_enabled = FakeVar(True)
        gui._player_alert_range = FakeVar(60.0)
        gui._player_alert_active = False
        gui._player_alert_last_bell = None
        gui._player_alert_last_blink = 0.0
        gui._player_alert_lit = True
        gui._player_alert_shown = -1
        gui._alert_badge = None
        gui._alert_dot = None
        gui._alert_label = None
        gui._header_border = None
        gui._root.bells = 0
        snapshot = {
            "localPlayer": {"id": 1, "x": 0.0, "y": 0.0},
            "players": [{"id": 2, "x": 10.0, "y": 0.0}],
        }
        with patch("ass_radar.relay.gui.play_alert") as play, patch.object(
            gui, "_snapshot_is_stale", return_value=False
        ):
            gui._update_player_alert(snapshot)
        play.assert_not_called()
        self.assertEqual(gui._root.bells, 0)

    def test_unknown_label_falls_back_to_the_default_sound(self) -> None:
        gui = make_gui(sound="Strange")
        self.assertEqual(gui._selected_sound(), DEFAULT_SOUND)


if __name__ == "__main__":
    unittest.main()

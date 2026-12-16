"""Headless tests for the saved window values and the combat presets.

These tests do not open a Tk window. They build a ``RadarGui`` without
``__init__`` and use fake variables and a fake window.
"""

import threading
import unittest

from ass_radar.relay.casting import DEFAULT_ROTATION
from ass_radar.relay.gui import (
    MAX_PRESETS,
    PRESET_NAME_MAX_LENGTH,
    WINDOW_MIN_HEIGHT,
    WINDOW_MIN_WIDTH,
    RadarGui,
    _presets_from_settings,
    _safe_window_geometry,
)


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value

    def set(self, value) -> None:
        self._value = value


class FakeWindow:
    def __init__(
        self,
        width: int = 1200,
        height: int = 800,
        x: int = 100,
        y: int = 50,
        state: str = "normal",
    ) -> None:
        self._values = (width, height, x, y)
        self._state = state

    def state(self) -> str:
        return self._state

    def winfo_width(self) -> int:
        return self._values[0]

    def winfo_height(self) -> int:
        return self._values[1]

    def winfo_x(self) -> int:
        return self._values[2]

    def winfo_y(self) -> int:
        return self._values[3]


class WindowSettingsTests(unittest.TestCase):
    def test_saved_size_and_position_are_restored(self) -> None:
        size = _safe_window_geometry(
            {"width": 1200, "height": 800, "x": 100, "y": 50}, 1920, 1080, 1280, 920
        )
        self.assertEqual(size, (1200, 800, 100, 50))

    def test_missing_or_bad_settings_use_the_defaults(self) -> None:
        expected = (1280, 920, None, None)
        self.assertEqual(
            _safe_window_geometry(None, 1920, 1080, 1280, 920), expected
        )
        self.assertEqual(
            _safe_window_geometry("bad", 1920, 1080, 1280, 920), expected
        )
        self.assertEqual(
            _safe_window_geometry({}, 1920, 1080, 1280, 920), expected
        )

    def test_too_small_and_off_screen_values_are_corrected(self) -> None:
        width, height, pos_x, pos_y = _safe_window_geometry(
            {"width": 50, "height": 20, "x": -9000, "y": 9000},
            1920,
            1080,
            1280,
            920,
        )
        self.assertEqual(width, WINDOW_MIN_WIDTH)
        self.assertEqual(height, WINDOW_MIN_HEIGHT)
        self.assertEqual(pos_x, 0)
        self.assertEqual(pos_y, 1080 - WINDOW_MIN_HEIGHT)

    def test_too_large_values_are_corrected(self) -> None:
        self.assertEqual(
            _safe_window_geometry(
                {"width": 99999, "height": 99999}, 1920, 1080, 1280, 920
            ),
            (1920, 1080, None, None),
        )

    def test_bool_and_text_values_use_the_default_size(self) -> None:
        self.assertEqual(
            _safe_window_geometry(
                {"width": True, "height": "big", "x": True, "y": None},
                1920,
                1080,
                1280,
                920,
            ),
            (1280, 920, None, None),
        )

    def test_window_values_are_measured(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        gui._root = FakeWindow()
        gui._saved_window = None
        self.assertEqual(
            gui._window_values(), {"width": 1200, "height": 800, "x": 100, "y": 50}
        )
        self.assertEqual(gui._saved_window, gui._window_values())

    def test_maximized_window_keeps_the_last_saved_values(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        saved = {"width": 1000, "height": 700, "x": 10, "y": 10}
        gui._saved_window = saved
        gui._root = FakeWindow(width=1920, height=1040, state="zoomed")
        self.assertEqual(gui._window_values(), saved)


def make_gui() -> RadarGui:
    gui = RadarGui.__new__(RadarGui)
    gui._lock = threading.Lock()
    gui._status_override = None
    gui._dirty = False
    gui._settings_save_after = None
    gui._presets = {}
    gui._preset_name = FakeVar("")
    gui._preset_choice = FakeVar("")
    gui._spells = list(DEFAULT_ROTATION)
    gui._spell_enabled_vars = {
        spec.name: FakeVar(spec.enabled) for spec in DEFAULT_ROTATION
    }
    gui._spell_cooldown_vars = {
        spec.name: FakeVar(f"{spec.cooldown:.1f}") for spec in DEFAULT_ROTATION
    }
    gui._spell_cast_vars = {
        spec.name: FakeVar(f"{spec.cast_time:.1f}") for spec in DEFAULT_ROTATION
    }
    gui._spell_confirm_vars = {
        spec.name: FakeVar(spec.confirm) for spec in DEFAULT_ROTATION
    }
    return gui


class CombatPresetTests(unittest.TestCase):
    def test_preset_is_saved_then_loaded(self) -> None:
        gui = make_gui()
        spell = DEFAULT_ROTATION[0].name
        gui._spell_cooldown_vars[spell].set("9.5")
        gui._spell_enabled_vars[spell].set(True)
        gui._preset_name.set("  PvP  ")
        gui._save_preset()

        self.assertIn("PvP", gui._presets)
        self.assertAlmostEqual(gui._presets["PvP"][spell]["cooldown"], 9.5)
        self.assertTrue(gui._presets["PvP"][spell]["enabled"])
        self.assertEqual(gui._preset_choice.get(), "PvP")
        self.assertEqual(gui._status_override, "Preset saved: PvP")

        gui._spell_cooldown_vars[spell].set("1.0")
        gui._spell_enabled_vars[spell].set(False)
        gui._load_preset()
        self.assertEqual(gui._spell_cooldown_vars[spell].get(), "9.5")
        self.assertTrue(gui._spell_enabled_vars[spell].get())
        self.assertEqual(gui._status_override, "Preset loaded: PvP")

    def test_preset_delete_removes_only_that_copy(self) -> None:
        gui = make_gui()
        gui._preset_name.set("First")
        gui._save_preset()
        gui._preset_name.set("Second")
        gui._save_preset()
        gui._preset_choice.set("First")
        gui._delete_preset()

        self.assertNotIn("First", gui._presets)
        self.assertIn("Second", gui._presets)
        self.assertEqual(gui._preset_choice.get(), "")
        self.assertEqual(gui._status_override, "Preset deleted: First")

    def test_empty_name_is_refused(self) -> None:
        gui = make_gui()
        gui._preset_name.set("   ")
        gui._save_preset()
        self.assertEqual(gui._presets, {})
        self.assertEqual(gui._status_override, "Preset not saved: type a name first")

        gui._preset_name.set("")
        gui._save_preset()
        self.assertEqual(gui._presets, {})

    def test_load_and_delete_need_a_choice(self) -> None:
        gui = make_gui()
        gui._load_preset()
        self.assertEqual(gui._status_override, "Preset not loaded: choose a preset first")
        gui._delete_preset()
        self.assertEqual(gui._status_override, "Preset not deleted: choose a preset first")

    def test_too_long_name_is_refused(self) -> None:
        gui = make_gui()
        gui._preset_name.set("x" * (PRESET_NAME_MAX_LENGTH + 1))
        gui._save_preset()
        self.assertEqual(gui._presets, {})
        self.assertIn("Preset not saved", gui._status_override)

    def test_preset_limit_is_kept(self) -> None:
        gui = make_gui()
        for index in range(MAX_PRESETS):
            gui._preset_name.set(f"P{index}")
            gui._save_preset()
        self.assertEqual(len(gui._presets), MAX_PRESETS)
        gui._preset_name.set("One more")
        gui._save_preset()
        self.assertEqual(len(gui._presets), MAX_PRESETS)
        self.assertIn("limit", gui._status_override)

    def test_bad_saved_presets_are_dropped(self) -> None:
        presets = _presets_from_settings(
            {
                " ": {"spell_1": {}},
                "ok": {"spell_1": {"cooldown": 9.0}},
                "bad": 5,
                "x" * (PRESET_NAME_MAX_LENGTH + 1): {"spell_1": {}},
            }
        )
        self.assertEqual(list(presets), ["ok"])
        self.assertEqual(_presets_from_settings(None), {})
        self.assertEqual(_presets_from_settings([1, 2]), {})


if __name__ == "__main__":
    unittest.main()

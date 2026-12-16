"""Headless tests for the GUI settings file."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ass_radar.relay.settings import load_settings, save_settings


class SettingsFileTests(unittest.TestCase):
    def test_round_trip_creates_missing_folders(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "nested" / "settings.json"
            values = {
                "combat_casting": True,
                "zoom": 1.5,
                "tiers": {"log": [5, 6]},
                "spells": {"spell_1": {"cooldown": 9.0}},
            }
            self.assertTrue(save_settings(values, path))
            self.assertEqual(load_settings(path), values)

    def test_missing_file_loads_empty(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertEqual(load_settings(path), {})

    def test_a_failed_save_keeps_the_old_file_and_removes_the_temp(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertTrue(save_settings({"zoom": 1.0}, path))
            with patch(
                "ass_radar.relay.settings.os.replace",
                side_effect=OSError("busy"),
            ):
                self.assertFalse(save_settings({"zoom": 2.0}, path))
            self.assertEqual(load_settings(path), {"zoom": 1.0})
            self.assertEqual(
                sorted(item.name for item in Path(temp).iterdir()),
                ["settings.json"],
            )

    def test_bad_or_non_dict_file_loads_empty(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(load_settings(path), {})
            path.write_text("[1, 2]", encoding="utf-8")
            self.assertEqual(load_settings(path), {})


if __name__ == "__main__":
    unittest.main()

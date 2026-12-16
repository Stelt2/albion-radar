"""Headless tests for the collapsible settings rail blocks.

These tests read the block table, the saved open state and a settings file from
before the blocks, so no Tk window opens.
"""

import tempfile
import unittest
from pathlib import Path

from ass_radar.relay.gui import (
    RAIL_BLOCKS,
    RAIL_BLOCKS_SETTING,
    RAIL_SECTIONS,
    _rail_block_state,
)
from ass_radar.relay.overlay import overlay_settings
from ass_radar.relay.settings import load_settings, save_settings

# A settings file written before the rail blocks, with every saved key.
OLD_SETTINGS = {
    "show_map_background": True,
    "show_height_mask": True,
    "show_labels": False,
    "show_players": True,
    "show_mobs": True,
    "show_resources": True,
    "show_chests": False,
    "show_objects": False,
    "path_to_resource": True,
    "combat_casting": False,
    "player_alert": True,
    "rare_alert": False,
    "debug_log": True,
    "sound": "bell",
    "sound_volume": 60,
    "sound_muted": False,
    "player_alert_range": 60.0,
    "resource_filter": "all",
    "node_order": "",
    "tiers": {"log": [5, 6]},
    "enchants": [0],
    "display_tiers": {"ore": [7]},
    "display_enchants": [],
    "zoom": 1.0,
    "height_padding": 1,
    "spells": {
        "spell_1": {"enabled": True, "cooldown": 8.0, "cast_time": 0.0, "confirm": False}
    },
    "presets": {},
    "window": {"width": 1200, "height": 800, "x": 10, "y": 20},
    "overlay": {"enabled": False, "size": "medium", "opacity": 85, "x": None, "y": None},
}


class RailBlockLayoutTests(unittest.TestCase):
    def test_the_blocks_are_in_the_expected_order(self) -> None:
        self.assertEqual(
            [key for key, _title, _open in RAIL_BLOCKS],
            ["map", "radar", "overlay"],
        )
        self.assertEqual(
            [title for _key, title, _open in RAIL_BLOCKS],
            ["MAP", "RADAR", "OVERLAY"],
        )

    def test_the_first_start_opens_map_and_radar_only(self) -> None:
        open_by_default = {
            key: open_by_default for key, _title, open_by_default in RAIL_BLOCKS
        }
        self.assertEqual(
            open_by_default,
            {"map": True, "radar": True, "overlay": False},
        )

    def test_every_section_sits_in_one_block_in_order(self) -> None:
        self.assertEqual(
            [title for _block, title in RAIL_SECTIONS],
            [
                "VIEW",
                "LAYERS",
                "RESOURCE FILTER",
                "TIERS",
                "RADAR FILTER",
                "OVERLAY",
            ],
        )
        block_order = [key for key, _title, _open in RAIL_BLOCKS]
        seen: list[str] = []
        for block, title in RAIL_SECTIONS:
            self.assertIn(block, block_order)
            self.assertNotIn(title, seen)
            seen.append(title)
        # The blocks are built in order, so a section never jumps back up.
        positions = [block_order.index(block) for block, _title in RAIL_SECTIONS]
        self.assertEqual(positions, sorted(positions))

    def test_every_block_holds_at_least_one_section(self) -> None:
        used = {block for block, _title in RAIL_SECTIONS}
        for key, _title, _open in RAIL_BLOCKS:
            self.assertIn(key, used)


class RailBlockStateTests(unittest.TestCase):
    def test_a_missing_key_uses_the_defaults(self) -> None:
        self.assertEqual(
            _rail_block_state({}),
            {"map": True, "radar": True, "overlay": False},
        )

    def test_a_saved_state_is_restored(self) -> None:
        saved = {
            RAIL_BLOCKS_SETTING: {
                "map": False,
                "radar": False,
                "overlay": True,
            }
        }
        self.assertEqual(
            _rail_block_state(saved),
            {"map": False, "radar": False, "overlay": True},
        )

    def test_a_removed_block_is_ignored(self) -> None:
        for key in ("app", "alerts"):
            state = _rail_block_state({RAIL_BLOCKS_SETTING: {key: True}})
            self.assertNotIn(key, state)
            self.assertEqual(state, _rail_block_state({}))

    def test_a_part_saved_state_keeps_the_other_defaults(self) -> None:
        state = _rail_block_state({RAIL_BLOCKS_SETTING: {"overlay": True}})
        self.assertTrue(state["overlay"])
        self.assertTrue(state["map"])
        self.assertTrue(state["radar"])

    def test_a_bad_saved_state_uses_the_defaults(self) -> None:
        defaults = _rail_block_state({})
        for bad in (
            {RAIL_BLOCKS_SETTING: "closed"},
            {RAIL_BLOCKS_SETTING: [True, False]},
            {RAIL_BLOCKS_SETTING: {"map": "yes", "radar": 1, "alerts": None}},
            {RAIL_BLOCKS_SETTING: None},
            None,
            "bad",
        ):
            self.assertEqual(_rail_block_state(bad), defaults)


class OldSettingsFileTests(unittest.TestCase):
    def test_a_file_from_before_the_blocks_still_loads(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertTrue(save_settings(OLD_SETTINGS, path))
            loaded = load_settings(path)
        self.assertEqual(loaded, OLD_SETTINGS)
        self.assertNotIn(RAIL_BLOCKS_SETTING, loaded)
        self.assertEqual(_rail_block_state(loaded), _rail_block_state({}))
        self.assertFalse(overlay_settings(loaded).enabled)

    def test_every_old_key_keeps_its_value(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertTrue(save_settings(OLD_SETTINGS, path))
            loaded = load_settings(path)
        for key, value in OLD_SETTINGS.items():
            self.assertIn(key, loaded)
            self.assertEqual(loaded[key], value)
        self.assertEqual(len(loaded), len(OLD_SETTINGS))

    def test_the_open_state_survives_a_save_and_a_load(self) -> None:
        values = dict(OLD_SETTINGS)
        values[RAIL_BLOCKS_SETTING] = {
            "map": True,
            "radar": False,
            "overlay": True,
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertTrue(save_settings(values, path))
            loaded = load_settings(path)
        self.assertEqual(_rail_block_state(loaded), values[RAIL_BLOCKS_SETTING])


if __name__ == "__main__":
    unittest.main()

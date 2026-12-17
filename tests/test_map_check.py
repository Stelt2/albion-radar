import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageDraw

from ass_radar.map_check import compare_masks
from ass_radar.relay.map_alignment import MapAlignmentManager


class MapCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        maps = self.root / "Maps"
        maps.mkdir()
        (self.root / "zones.json").write_text(json.dumps({
            "0220": {"name": "Test", "bounds": {"min": [0, 0], "max": [9, 9]}}
        }), encoding="utf-8")
        base = Image.new("L", (9, 9), 255)
        base.save(maps / "0220_height.png")
        self.variant = self.root / "variant.png"
        ImageDraw.Draw(base).line((4, 1, 4, 7), fill=0)
        base.save(self.variant)

    def test_selects_another_mask_for_the_same_zone_and_session(self) -> None:
        alignment = MapAlignmentManager(root_dir=self.root)
        self.assertTrue(alignment.on_zone_change("0220", 1))
        self.assertTrue(alignment.on_zone_change("0220", 1, mask_override=self.variant))
        self.assertEqual(alignment.active_mask_image.getpixel((4, 4)), 0)
        self.assertGreater(alignment.active_mask_overlay.getpixel((4, 4))[3], 0)
        self.assertFalse(alignment.on_zone_change("0220", 1, mask_override=self.variant))
        self.assertTrue(alignment.on_zone_change("0220", 1))
        self.assertEqual(alignment.active_mask_image.getpixel((4, 4)), (255, 255, 255))
        self.assertEqual(alignment.active_mask_overlay.getpixel((4, 4))[3], 0)

    def test_the_same_coordinates_take_a_detour_with_the_variant(self) -> None:
        report = compare_masks("0220", self.variant, (2.5, 4.5), (6.5, 4.5), root_dir=self.root)
        self.assertEqual(report["changedCells"], 7)
        self.assertTrue(report["routeChanged"])
        self.assertEqual(report["routes"]["A"]["lengthWorldUnits"], 4)
        self.assertGreater(report["routes"]["B"]["lengthWorldUnits"], 4)

    def test_missing_mask_does_not_fall_back_to_the_baseline(self) -> None:
        with self.assertRaises(FileNotFoundError):
            compare_masks("0220", self.root / "missing.png", (1, 1), (2, 2), root_dir=self.root)

    def test_rejects_mismatched_mask_sizes(self) -> None:
        Image.new("L", (10, 10), 255).save(self.variant)
        with self.assertRaisesRegex(ValueError, "unterschiedliche Abmessungen"):
            compare_masks("0220", self.variant, (1, 1), (2, 2), root_dir=self.root)

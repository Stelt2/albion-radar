"""Tests for the item name table and the quality labels."""

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ass_radar.relay.item_names import (
    ITEM_NAMES_PATH,
    clear_item_names_cache,
    item_name,
    load_item_names,
    quality_label,
    quality_short,
    readable_item_id,
)


class ItemNameTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_item_names_cache()

    def tearDown(self) -> None:
        clear_item_names_cache()

    def test_a_known_id_gets_its_real_name(self) -> None:
        self.assertEqual(item_name("T4_OFF_SHIELD"), "Adept's Shield")

    def test_the_enchant_suffix_is_removed(self) -> None:
        self.assertEqual(item_name(None, "T4_OFF_SHIELD@3"), "Adept's Shield")

    def test_an_unknown_id_falls_back_to_a_readable_id(self) -> None:
        self.assertEqual(item_name("T8_FAKE_ITEM_X"), "FAKE ITEM X")

    def test_a_missing_file_does_not_raise(self) -> None:
        with TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.txt"
            self.assertEqual(
                item_name("T4_OFF_SHIELD", path=missing), "OFF SHIELD"
            )

    def test_the_table_ships_with_the_package(self) -> None:
        self.assertTrue(ITEM_NAMES_PATH.is_file())
        self.assertGreater(ITEM_NAMES_PATH.stat().st_size, 700_000)

    def test_the_parse_is_under_a_tenth_of_a_second(self) -> None:
        start = time.perf_counter()
        names = load_item_names()
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 0.1)
        self.assertGreater(len(names), 3000)

    def test_the_table_is_cached(self) -> None:
        first = load_item_names()
        self.assertIs(first, load_item_names())

    def test_the_quality_short_form(self) -> None:
        self.assertEqual(
            [quality_short(value) for value in range(1, 6)],
            ["N1", "G2", "O3", "E4", "M5"],
        )
        self.assertEqual(quality_short(None), "-")

    def test_the_quality_word_and_number(self) -> None:
        self.assertEqual(quality_label(4), "Excellent 4")
        self.assertEqual(quality_label(None), "-")

    def test_the_readable_id_strips_the_tier_and_enchant(self) -> None:
        self.assertEqual(
            readable_item_id("T8_2H_SHAPESHIFTER_SET3@2"),
            "2H SHAPESHIFTER SET3",
        )

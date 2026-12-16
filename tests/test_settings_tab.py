"""Tests for the SETTINGS tab, the MARKET tab and the shorter rail.

The layout tests read the tables and run anywhere. The widget tests build the
real window against a hidden Tk root, so they need a display and skip without
one. They patch the settings file, so they never read or write the user file.
"""

import json
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from ass_radar.relay.gui import RAIL_SECTIONS, SETTINGS_SECTIONS, RadarGui
from ass_radar.relay.ui_theme import DANGER

_REAL_TK = tk.Tk

# The controls that live only in the SETTINGS tab, by their visible text.
MOVED_LABELS = (
    "Node priority",
    "Heightmap pad",
    "Skip nodes with 4 charges or less",
    "LEGEND",
    "ALERTS",
    "SOUND",
    "Volume",
    "Mute",
    "Test sound",
    "Debug log file",
    "Player alert",
    "Rare node alert",
    "Range",
)

# The controls that live only in the rail, by their visible text.
RAIL_LABELS = (
    "VIEW",
    "LAYERS",
    "RESOURCE FILTER",
    "TIERS",
    "RADAR FILTER",
    "OVERLAY",
    "Fit to screen",
    "Reset view",
    "Zoom",
    "Map background",
    "Height mask",
    "Labels",
    "Players",
    "Mobs",
    "Resources",
    "Chests",
    "Objects",
    "Path to resource",
    "Floating overlay",
    "Size",
    "Opacity",
    "Repath",
    "Start auto move",
)

# Labels that must appear exactly once in the whole window.
UNIQUE_LABELS = (
    "Fit to screen",
    "Reset view",
    "Zoom",
    "Path to resource",
    "Range",
    "Floating overlay",
    "Size",
    "Opacity",
    "Node priority",
    "Heightmap pad",
    "Volume",
    "Mute",
    "Test sound",
    "Debug log file",
    "Sell order (2.5% fee)",
)


class SettingsTabLayoutTests(unittest.TestCase):
    def test_the_tab_lists_the_moved_cards_in_order(self) -> None:
        self.assertEqual(
            SETTINGS_SECTIONS,
            (
                "RESOURCE FILTER",
                "LEGEND",
                "AUTO MOVE",
                "ALERTS",
                "SOUND",
                "LOG",
                "PHONE PANEL",
            ),
        )

    def test_the_rail_keeps_only_the_playing_sections(self) -> None:
        self.assertEqual(
            [section for _block, section in RAIL_SECTIONS],
            [
                "VIEW",
                "LAYERS",
                "RESOURCE FILTER",
                "TIERS",
                "RADAR FILTER",
                "OVERLAY",
            ],
        )

    def test_no_tab_section_stays_in_the_rail(self) -> None:
        rail = {section for _block, section in RAIL_SECTIONS}
        for section in ("LEGEND", "ALERTS", "SOUND", "LOG"):
            self.assertNotIn(section, rail)

    def test_no_rail_section_sits_in_the_tab(self) -> None:
        for section in ("TIERS", "RADAR FILTER"):
            self.assertNotIn(section, SETTINGS_SECTIONS)
        self.assertIn("TIERS", {section for _block, section in RAIL_SECTIONS})

    def test_the_resources_card_keeps_a_part_in_each_place(self) -> None:
        rail = {section for _block, section in RAIL_SECTIONS}
        self.assertIn("RESOURCE FILTER", rail)
        self.assertIn("RESOURCE FILTER", SETTINGS_SECTIONS)


def _tk_available() -> bool:
    """Say whether this machine can open a Tk window."""
    try:
        root = _REAL_TK()
    except tk.TclError:
        return False
    root.destroy()
    return True


def _hidden_root() -> Any:
    """Return a Tk root that never shows a window."""
    root = _REAL_TK()
    root.withdraw()
    return root


def _collect_texts(widget: Any, found: list[str]) -> None:
    """Collect the visible text of the widgets that show it.

    The theme buttons and chips keep their label in ``_text`` and draw it only
    when they are shown, so that field is read too.
    """
    widget_class = ""
    try:
        widget_class = widget.winfo_class()
    except (tk.TclError, AttributeError):
        return
    theme_text = getattr(widget, "_text", None)
    if isinstance(theme_text, str) and theme_text.strip():
        found.append(theme_text)
    if widget_class in (
        "Label",
        "Checkbutton",
        "Button",
        "Radiobutton",
        "Message",
    ):
        try:
            text = widget.cget("text")
        except (tk.TclError, AttributeError):
            text = ""
        if isinstance(text, str) and text.strip():
            found.append(text)
    for child in widget.winfo_children():
        _collect_texts(child, found)


def _texts(widget: Any) -> list[str]:
    found: list[str] = []
    _collect_texts(widget, found)
    return found


def _tab_titles(gui: RadarGui) -> list[str]:
    return [getattr(button, "_text", "") for _page, button in gui._notebook._pages]


def _tab_page(gui: RadarGui, title: str) -> Any:
    for page, button in gui._notebook._pages:
        if getattr(button, "_text", "") == title:
            return page
    raise AssertionError(f"the window has no {title} tab")


def _market_feed() -> Any:
    """Return three recent city offers with matching Black Market orders."""
    from ass_radar.relay.market_feed import MarketFeed

    now = int(time.time() * 1000)
    group = "T8_2H_SHAPESHIFTER_SET3"

    def city(ident: int, tier: int, enchant: int, quality: int, price: int, amount: int, location: str) -> dict[str, Any]:
        return {
            "Id": ident,
            "UnitPriceSilver": price * 10000,
            "Amount": amount,
            "Tier": tier,
            "AuctionType": "offer",
            "ItemTypeId": f"{group}@{enchant}",
            "ItemGroupTypeId": group,
            "EnchantmentLevel": enchant,
            "QualityLevel": quality,
            "LocationId": location,
        }

    def bm(ident: int, tier: int, enchant: int, quality: int, price: int, amount: int) -> dict[str, Any]:
        return {
            "Id": ident,
            "UnitPriceSilver": price * 10000,
            "Amount": amount,
            "Tier": tier,
            "AuctionType": "request",
            "ItemTypeId": f"{group}@{enchant}",
            "ItemGroupTypeId": group,
            "EnchantmentLevel": enchant,
            "QualityLevel": quality,
            "BuyerName": "@BLACK_MARKET",
        }

    feed = MarketFeed()
    feed.ingest(
        "response",
        1,
        {
            0: [
                json.dumps(city(1, 8, 3, 5, 4_486_953, 3, "Martlock")),
                json.dumps(bm(2, 8, 3, 5, 5_200_000, 5)),
                json.dumps(city(3, 5, 0, 3, 1_000_000, 2, "Bridgewatch")),
                json.dumps(bm(4, 5, 0, 3, 1_300_000, 4)),
                json.dumps(city(5, 8, 0, 4, 2_000_000, 1, "Thetford")),
                json.dumps(bm(6, 8, 0, 4, 2_600_000, 2)),
            ],
            253: 81,
        },
        zone="Thetford",
        now_ms=now - 12 * 60 * 1000,
    )
    return feed


def _simple_feed(
    *,
    city: bool = True,
    bm: bool = True,
    city_enchant: int = 3,
    bm_enchant: int = 3,
    bm_group: str | None = None,
    age_ms: int = 12 * 60 * 1000,
    zone: str = "Thetford",
) -> Any:
    """Return a small feed with one city offer and/or one Black Market order."""
    from ass_radar.relay.market_feed import MarketFeed

    now = int(time.time() * 1000)
    group = "T8_2H_SHAPESHIFTER_SET3"
    objects = []
    if city:
        objects.append(
            {
                "Id": 1,
                "UnitPriceSilver": 4_486_953 * 10000,
                "Amount": 3,
                "Tier": 8,
                "AuctionType": "offer",
                "ItemTypeId": f"{group}@{city_enchant}",
                "ItemGroupTypeId": group,
                "EnchantmentLevel": city_enchant,
                "QualityLevel": 5,
                "LocationId": "Martlock",
            }
        )
    if bm:
        objects.append(
            {
                "Id": 2,
                "UnitPriceSilver": 5_200_000 * 10000,
                "Amount": 5,
                "Tier": 8,
                "AuctionType": "request",
                "ItemTypeId": f"{bm_group or group}@{bm_enchant}",
                "ItemGroupTypeId": bm_group or group,
                "EnchantmentLevel": bm_enchant,
                "QualityLevel": 5,
                "LocationId": None,
                "BuyerName": "@BLACK_MARKET",
            }
        )
    feed = MarketFeed()
    feed.ingest(
        "response",
        1,
        {0: [json.dumps(item) for item in objects], 253: 81},
        zone=zone,
        now_ms=now - age_ms,
    )
    return feed


def _real_feed() -> Any:
    """Return the saved Thetford city offer and the real Black Market order."""
    from ass_radar.relay.market_feed import MarketFeed

    now = int(time.time() * 1000)
    group = "T8_2H_SHAPESHIFTER_SET3"
    bm = {
        "Id": 21545,
        "UnitPriceSilver": 44869530000,
        "Amount": 1,
        "Tier": 8,
        "IsFinished": False,
        "AuctionType": "request",
        "BuyerName": "@BLACK_MARKET",
        "ItemTypeId": f"{group}@3",
        "ItemGroupTypeId": group,
        "EnchantmentLevel": 3,
        "QualityLevel": 5,
        "LocationId": None,
    }
    city = {
        "Id": 90001,
        "UnitPriceSilver": 40000000000,
        "Amount": 1,
        "Tier": 8,
        "IsFinished": False,
        "AuctionType": "offer",
        "ItemTypeId": f"{group}@3",
        "ItemGroupTypeId": group,
        "EnchantmentLevel": 3,
        "QualityLevel": 5,
        "LocationId": "0007",
    }
    feed = MarketFeed()
    feed.ingest(
        "response",
        1,
        {0: [json.dumps(city), json.dumps(bm)], 253: 81},
        zone="Thetford",
        now_ms=now,
    )
    return feed


def _loss_feed() -> Any:
    """Return one fresh flip that loses 400,000 silver per unit."""
    from ass_radar.relay.market_feed import MarketFeed

    now = int(time.time() * 1000)
    group = "T8_2H_SHAPESHIFTER_SET3"
    city = {
        "Id": 1,
        "UnitPriceSilver": 5_000_000 * 10000,
        "Amount": 3,
        "Tier": 8,
        "AuctionType": "offer",
        "ItemTypeId": f"{group}@3",
        "ItemGroupTypeId": group,
        "EnchantmentLevel": 3,
        "QualityLevel": 5,
        "LocationId": "Martlock",
    }
    bm = {
        "Id": 2,
        "UnitPriceSilver": 5_000_000 * 10000,
        "Amount": 5,
        "Tier": 8,
        "AuctionType": "request",
        "ItemTypeId": f"{group}@3",
        "ItemGroupTypeId": group,
        "EnchantmentLevel": 3,
        "QualityLevel": 5,
        "LocationId": None,
        "BuyerName": "@BLACK_MARKET",
    }
    feed = MarketFeed()
    feed.ingest(
        "response",
        1,
        {0: [json.dumps(city), json.dumps(bm)], 253: 81},
        zone="Thetford",
        now_ms=now - 60 * 1000,
    )
    return feed


def _known_feed() -> Any:
    """Return one item that is in the shipped AlbionFlipper list."""
    from ass_radar.relay.market_feed import MarketFeed

    now = int(time.time() * 1000)
    group = "T8_2H_TOOL_PICK"
    city = {
        "Id": 1,
        "UnitPriceSilver": 4_000_000 * 10000,
        "Amount": 1,
        "Tier": 8,
        "AuctionType": "offer",
        "ItemTypeId": f"{group}@3",
        "ItemGroupTypeId": group,
        "EnchantmentLevel": 3,
        "QualityLevel": 4,
        "LocationId": "Martlock",
    }
    sell = {
        "Id": 2,
        "UnitPriceSilver": 5_000_000 * 10000,
        "Amount": 1,
        "Tier": 8,
        "AuctionType": "request",
        "ItemTypeId": f"{group}@3",
        "ItemGroupTypeId": group,
        "EnchantmentLevel": 3,
        "QualityLevel": 4,
        "LocationId": "Fort Sterling",
        "BuyerName": "Buyer",
    }
    feed = MarketFeed()
    feed.ingest(
        "response",
        1,
        {0: [json.dumps(city), json.dumps(sell)], 253: 81},
        zone="Thetford",
        now_ms=now,
    )
    return feed


@unittest.skipUnless(_tk_available(), "Tk needs a display")
class SettingsTabWidgetTests(unittest.TestCase):
    """Build the real window once, then read the texts of each part."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._patches = [
            patch("tkinter.Tk", side_effect=_hidden_root),
            patch("ass_radar.relay.gui.load_settings", return_value={}),
            patch("ass_radar.relay.gui.save_settings", return_value=True),
        ]
        for item in cls._patches:
            item.start()
        cls.gui = RadarGui()
        cls.gui._root.update_idletasks()
        # The canvas holds the scrolling cards; its master also holds the
        # pinned Repath and Start auto move buttons.
        cls.rail = _texts(cls.gui._rail_canvas.master)
        cls.tab = _texts(_tab_page(cls.gui, "Settings"))
        cls.window = _texts(cls.gui._root)

    @classmethod
    def tearDownClass(cls) -> None:
        gui = getattr(cls, "gui", None)
        if gui is not None:
            gui._root.destroy()
        for item in reversed(getattr(cls, "_patches", [])):
            item.stop()

    def test_the_market_tab_sits_before_settings(self) -> None:
        self.assertEqual(
            _tab_titles(self.gui),
            ["Radar", "Overview", "Combat", "MARKET", "Settings"],
        )

    def test_every_moved_control_is_in_the_settings_tab(self) -> None:
        for label in MOVED_LABELS:
            self.assertIn(label, self.tab)

    def test_every_kept_control_is_still_in_the_rail(self) -> None:
        for label in RAIL_LABELS:
            self.assertIn(label, self.rail)

    def test_the_moved_controls_left_the_rail(self) -> None:
        for label in MOVED_LABELS:
            self.assertNotIn(label, self.rail)

    def test_each_of_these_controls_exists_once_in_the_window(self) -> None:
        for label in UNIQUE_LABELS:
            self.assertEqual(self.window.count(label), 1, label)

    def test_the_alert_controls_are_in_the_tab_and_not_the_rail(self) -> None:
        for label in ("ALERTS", "Player alert", "Rare node alert", "Range"):
            self.assertIn(label, self.tab)
            self.assertNotIn(label, self.rail)

    def test_the_tiers_and_the_radar_filter_are_in_the_rail(self) -> None:
        for label in ("TIERS", "RADAR FILTER"):
            self.assertIn(label, self.rail)
            self.assertNotIn(label, self.tab)

    def test_the_tier_chips_are_only_in_the_rail(self) -> None:
        self.assertGreater(self.rail.count("T5"), 0)
        self.assertEqual(self.tab.count("T5"), 0)

    def test_the_layer_switches_are_only_in_the_rail(self) -> None:
        self.assertIn("Height mask", self.rail)
        self.assertNotIn("Height mask", self.tab)

    def test_the_market_has_two_city_groups(self) -> None:
        self.assertIn("Buy in", self.window)
        self.assertIn("Sell in", self.window)

    def test_the_premium_switch_sets_the_tax_to_four(self) -> None:
        self.gui._market_premium.set(True)
        self.gui._on_market_premium_changed()
        self.assertEqual(self.gui._market_tax.get(), 4)
        self.gui._market_premium.set(False)
        self.gui._on_market_premium_changed()
        self.assertEqual(self.gui._market_tax.get(), 8)

    def _reset_market_filters(self, *, min_profit: int = 0) -> None:
        self.gui._market_cart.clear()
        self.gui._market_tier_var.set("All")
        self.gui._market_enchant_var.set("All")
        self.gui._market_quality_var.set("All")
        for variable in self.gui._market_buy_cities.values():
            variable.set(True)
        for variable in self.gui._market_sell_cities.values():
            variable.set(True)
        self.gui._market_max_age.set(1440)
        self.gui._market_min_profit.set(min_profit)
        self.gui._market_setup_fee.set(False)
        self.gui._market_premium.set(False)
        self.gui._market_tax.set(8)
        self.gui._market_sort_column = "total"
        self.gui._market_sort_reverse = True

    def _load_market(self) -> None:
        patcher = patch("ass_radar.relay.market_tab.MARKET_FEED", _market_feed())
        patcher.start()
        self.addCleanup(patcher.stop)
        self._reset_market_filters()
        self.gui._find_flips()

    def _empty_message(self, feed: Any, *, max_age: int = 1440) -> str:
        patcher = patch("ass_radar.relay.market_tab.MARKET_FEED", feed)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._reset_market_filters()
        self.gui._market_max_age.set(max_age)
        self.gui._find_flips()
        return self.gui._market_empty_var.get()

    def test_the_market_filters_are_saved(self) -> None:
        self.gui._market_tier_var.set("6")
        self.gui._market_enchant_var.set("2")
        self.gui._market_quality_var.set("4")
        self.gui._market_buy_cities["Martlock"].set(False)
        self.gui._market_sell_cities["Black Market"].set(False)
        self.gui._market_setup_fee.set(True)
        self.gui._market_max_age.set(600)
        self.gui._market_auto_refresh.set(False)
        data = self.gui._collect_settings()
        self.assertEqual(data["market_tier"], "6")
        self.assertEqual(data["market_enchant"], "2")
        self.assertEqual(data["market_quality"], "4")
        self.assertFalse(data["market_buy_cities"]["Martlock"])
        self.assertFalse(data["market_sell_cities"]["Black Market"])
        self.assertTrue(data["market_setup_fee"])
        self.assertEqual(data["market_max_age"], 600)
        self.assertFalse(data["market_auto_refresh"])
        self.gui._apply_market_filters(data)
        self.assertEqual(self.gui._market_tier_var.get(), "6")
        self.assertFalse(self.gui._market_buy_cities["Martlock"].get())
        self.assertFalse(self.gui._market_sell_cities["Black Market"].get())
        self.assertTrue(self.gui._market_setup_fee.get())

    def test_the_old_market_and_flips_cards_are_gone(self) -> None:
        for label in ("MARKET", "FLIPS", "Market tax", "Min profit", "Premium"):
            self.assertNotIn(label, self.tab)

    def test_the_tier_filter_drops_and_keeps_rows(self) -> None:
        self._load_market()
        self.assertEqual(len(self.gui._market_flips), 3)
        self.gui._market_tier_var.set("5")
        self.gui._find_flips()
        self.assertEqual(len(self.gui._market_flips), 1)
        self.assertEqual(self.gui._market_flips[0].city_offer.tier, 5)

    def test_the_enchant_filter_drops_and_keeps_rows(self) -> None:
        self._load_market()
        self.gui._market_enchant_var.set("3")
        self.gui._find_flips()
        self.assertEqual(len(self.gui._market_flips), 1)
        self.assertEqual(self.gui._market_flips[0].city_offer.enchantment, 3)

    def test_the_quality_filter_drops_and_keeps_rows(self) -> None:
        self._load_market()
        self.gui._market_quality_var.set("3")
        self.gui._find_flips()
        self.assertEqual(len(self.gui._market_flips), 1)
        self.assertEqual(self.gui._market_flips[0].city_offer.quality, 3)

    def test_the_city_filter_drops_and_keeps_rows(self) -> None:
        self._load_market()
        self.gui._market_buy_cities["Martlock"].set(False)
        self.gui._find_flips()
        cities = [flip.city_offer.location for flip in self.gui._market_flips]
        self.assertEqual(len(cities), 2)
        self.assertNotIn("Martlock", cities)

    def test_a_filter_change_rebuilds_the_table(self) -> None:
        self._load_market()
        self.assertEqual(len(self.gui._market_flips), 3)
        self.gui._market_tier_var.set("5")
        with patch.object(self.gui, "_schedule_settings_save"):
            self.gui._on_market_filter_changed()
        self.assertEqual(len(self.gui._market_flips), 1)
        self.assertEqual(self.gui._market_flips[0].city_offer.tier, 5)

    def test_a_saved_tax_is_not_changed_by_premium_on_load(self) -> None:
        self.gui._settings = {"market_tax": 6, "market_premium": True}
        self.gui._apply_settings()
        self.assertEqual(self.gui._market_tax.get(), 6)
        self.gui._settings = {}

    def test_a_near_miss_does_not_hide_a_later_valid_pair(self) -> None:
        from ass_radar.relay.market_feed import MarketFeed

        now = int(time.time() * 1000)
        group = "T8_2H_SHAPESHIFTER_SET3"
        other = "T8_MAIN_SWORD"

        def row(
            ident: int,
            auction_type: str,
            enchant: int,
            quality: int,
            price: int,
            location: str | None,
            buyer: str,
            item: str,
        ) -> dict[str, Any]:
            return {
                "Id": ident,
                "UnitPriceSilver": price * 10000,
                "Amount": 1,
                "Tier": 8,
                "AuctionType": auction_type,
                "ItemTypeId": f"{item}@{enchant}",
                "ItemGroupTypeId": item,
                "EnchantmentLevel": enchant,
                "QualityLevel": quality,
                "LocationId": location,
                "BuyerName": buyer,
            }

        feed = MarketFeed()
        feed.ingest(
            "response",
            1,
            {
                0: [
                    json.dumps(row(1, "offer", 3, 3, 4_000_000, "Martlock", "", group)),
                    json.dumps(
                        row(2, "request", 3, 5, 5_200_000, None, "@BLACK_MARKET", group)
                    ),
                    json.dumps(row(3, "offer", 0, 5, 1_000_000, "Martlock", "", other)),
                    json.dumps(
                        row(4, "request", 0, 5, 1_300_000, None, "@BLACK_MARKET", other)
                    ),
                ],
                253: 81,
            },
            zone="Thetford",
            now_ms=now,
        )
        self._reset_market_filters()
        self.assertIsNone(self.gui._near_miss_line(feed.offers()))

    def test_the_sell_city_filter_drops_every_black_market_row(self) -> None:
        self._load_market()
        self.gui._market_sell_cities["Black Market"].set(False)
        self.gui._find_flips()
        self.assertEqual(self.gui._market_flips, [])
        self.assertIn("no buy order in Black Market", self.gui._market_empty_var.get())

    def test_a_heading_sorts_and_a_second_click_reverses(self) -> None:
        self._load_market()
        self.assertIn("▼", self.gui._market_tree.heading("total", "text"))
        self.gui._sort_market_table("buy")
        self.assertEqual(self.gui._market_sort_column, "buy")
        self.assertFalse(self.gui._market_sort_reverse)
        self.assertIn("▲", self.gui._market_tree.heading("buy", "text"))
        buys = [flip.city_offer.unit_price_silver for flip in self.gui._market_flips]
        self.assertEqual(buys, sorted(buys))
        self.gui._sort_market_table("buy")
        self.assertTrue(self.gui._market_sort_reverse)
        self.assertIn("▼", self.gui._market_tree.heading("buy", "text"))
        buys = [flip.city_offer.unit_price_silver for flip in self.gui._market_flips]
        self.assertEqual(buys, sorted(buys, reverse=True))

    def test_the_plus_cell_adds_to_the_cart(self) -> None:
        self._load_market()
        row = self.gui._market_tree.get_children()[0]
        flip = self.gui._market_row_flips[row]
        self.assertIsNotNone(self.gui._add_flip_to_cart(row))
        self.assertEqual(len(self.gui._market_cart), 1)
        self.assertIn(flip.city_offer.key, self.gui._market_cart)

    def test_a_double_click_adds_to_the_cart(self) -> None:
        self._load_market()
        row = self.gui._market_tree.get_children()[0]
        with patch.object(self.gui._market_tree, "identify_row", return_value=row):
            self.gui._on_market_tree_double_click(SimpleNamespace(x=5, y=5))
        self.assertEqual(len(self.gui._market_cart), 1)

    def test_the_cart_totals(self) -> None:
        self._load_market()
        rows = self.gui._market_tree.get_children()
        self.gui._add_flip_to_cart(rows[0])
        self.gui._add_flip_to_cart(rows[1])
        buy, sell, profit, size = self.gui._cart_totals()
        self.assertEqual(buy, 15_460_859)
        self.assertEqual(sell, 18_200_000)
        self.assertEqual(profit, 1_283_141)
        self.assertEqual(size, 5)

    def test_removing_a_cart_row(self) -> None:
        self._load_market()
        row = self.gui._market_tree.get_children()[0]
        self.gui._add_flip_to_cart(row)
        self.gui._market_cart_tree.selection_set("cart-0")
        self.gui._remove_cart_row()
        self.assertEqual(self.gui._market_cart, {})

    def test_a_flip_older_than_max_age_leaves_the_cart(self) -> None:
        self._load_market()
        row = self.gui._market_tree.get_children()[0]
        self.gui._add_flip_to_cart(row)
        self.assertEqual(len(self.gui._market_cart), 1)
        self.gui._market_max_age.set(5)
        self.gui._find_flips()
        self.assertEqual(self.gui._market_cart, {})

    def test_a_click_copies_the_cell_text(self) -> None:
        self._load_market()
        row = self.gui._market_tree.get_children()[0]
        text = self.gui._market_cell_text(row, "#4")
        self.assertEqual(text, "3")
        self.assertEqual(self.gui._copy_market_cell(row, "#4"), text)
        self.assertEqual(self.gui._status_override, f"Copied: {text}")

    def test_a_negative_min_profit_is_saved_and_loaded(self) -> None:
        self.gui._market_min_profit.set(-500_000)
        data = self.gui._collect_settings()
        self.assertEqual(data["market_min_profit"], -500_000)
        self.gui._market_min_profit.set(0)
        self.gui._settings = {"market_min_profit": -500_000}
        self.gui._apply_settings()
        self.assertEqual(self.gui._market_min_profit.get(), -500_000)
        self.gui._settings = {}
        self.gui._apply_settings()
        self.assertEqual(self.gui._market_min_profit.get(), -10_000_000)

    def test_a_negative_row_uses_the_loss_colour(self) -> None:
        patcher = patch("ass_radar.relay.market_tab.MARKET_FEED", _loss_feed())
        patcher.start()
        self.addCleanup(patcher.stop)
        self._reset_market_filters(min_profit=-10_000_000)
        self.gui._find_flips()
        row = self.gui._market_tree.get_children()[0]
        self.assertIn("loss-even", self.gui._market_tree.item(row, "tags"))
        self.assertEqual(
            str(self.gui._market_tree.tag_configure("loss-even", "foreground")),
            DANGER,
        )
        total = self.gui._market_cell_text(row, "#11")
        self.assertTrue(total.startswith("-"), total)

    def test_each_empty_state_line(self) -> None:
        cases = (
            (
                "No prices yet: turn Market watch on and open a market in the game.",
                _simple_feed(city=False, bm=False),
                1440,
            ),
            (
                "No city sell offers: open a city market and flip a few pages.",
                _simple_feed(city=False),
                1440,
            ),
            (
                "No buy orders: open a city market or the Black Market and flip a few pages.",
                _simple_feed(bm=False),
                1440,
            ),
            (
                "All prices are older than the max age.",
                _simple_feed(age_ms=13 * 60 * 1000),
                5,
            ),
        )
        for expected, feed, max_age in cases:
            with self.subTest(expected):
                self.assertEqual(
                    self._empty_message(feed, max_age=max_age), expected
                )
                self.assertNotEqual(
                    self.gui._market_empty_label.winfo_manager(), "", expected
                )

    def test_the_empty_line_hides_when_a_row_appears(self) -> None:
        self._load_market()
        self.assertEqual(self.gui._market_empty_var.get(), "")
        self.assertEqual(self.gui._market_empty_label.winfo_manager(), "")

    def test_the_empty_line_names_a_near_miss(self) -> None:
        line = self._empty_message(_simple_feed(city_enchant=3, bm_enchant=2))
        self.assertIn("SHAPESHIFTER", line)
        self.assertIn("Martlock", line)
        self.assertIn("enchantment 3", line)
        self.assertIn("has 2", line)

    def test_the_near_miss_names_the_missing_side(self) -> None:
        line = self._empty_message(_simple_feed(bm_group="T8_MAIN_SWORD"))
        self.assertIn("no buy order in Martlock", line)

    def test_the_real_thetford_pair_shows_a_row(self) -> None:
        patcher = patch("ass_radar.relay.market_tab.MARKET_FEED", _real_feed())
        patcher.start()
        self.addCleanup(patcher.stop)
        self._reset_market_filters(min_profit=-10_000_000)
        self.gui._find_flips()
        rows = self.gui._market_tree.get_children()
        self.assertEqual(len(rows), 1)
        self.assertIn(
            "SHAPESHIFTER", self.gui._market_cell_text(rows[0], "#2")
        )
        self.assertEqual(self.gui._market_cell_text(rows[0], "#6"), "Thetford")
        self.assertEqual(
            self.gui._market_cell_text(rows[0], "#8"), "Black Market"
        )

    def test_a_known_item_shows_its_real_name_and_columns(self) -> None:
        patcher = patch("ass_radar.relay.market_tab.MARKET_FEED", _known_feed())
        patcher.start()
        self.addCleanup(patcher.stop)
        self._reset_market_filters(min_profit=-10_000_000)
        self.gui._find_flips()
        rows = self.gui._market_tree.get_children()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(
            [
                self.gui._market_tree.heading(column, "text")
                for column in ("item", "tier", "ench", "quality")
            ],
            ["Item", "Tier", "Ench", "Qual"],
        )
        self.assertEqual(
            self.gui._market_cell_text(row, "#2"), "Elder's Pickaxe"
        )
        self.assertEqual(self.gui._market_cell_text(row, "#3"), "8")
        self.assertEqual(self.gui._market_cell_text(row, "#4"), "3")
        self.assertEqual(self.gui._market_cell_text(row, "#5"), "E4")
        self.assertEqual(self.gui._market_cell_text(row, "#6"), "Martlock")
        self.assertEqual(
            self.gui._market_cell_text(row, "#8"), "Fort Sterling"
        )
        self.assertEqual(self.gui._market_cell_text(row, "#9"), "5,000,000")
        self.assertEqual(self.gui._market_cell_text(row, "#10"), "600,000")
        self.assertEqual(self.gui._market_cell_text(row, "#11"), "600,000")
        self.assertEqual(self.gui._market_cell_text(row, "#12"), "1")
        self.gui._add_flip_to_cart(row)
        self.assertEqual(
            tuple(self.gui._market_cart_tree.item("cart-0", "values")),
            (
                "Elder's Pickaxe",
                "8",
                "3",
                "E4",
                "4,000,000",
                "5,000,000",
                "600,000",
                "1",
            ),
        )
        widths = sum(
            int(self.gui._market_tree.column(column, "width"))
            for column in self.gui._market_tree["columns"]
        )
        self.assertLessEqual(widths, 1000)

    def test_the_setup_fee_switch_redraws_the_profit(self) -> None:
        patcher = patch("ass_radar.relay.market_tab.MARKET_FEED", _known_feed())
        patcher.start()
        self.addCleanup(patcher.stop)
        self._reset_market_filters(min_profit=-10_000_000)
        self.gui._find_flips()
        row = self.gui._market_tree.get_children()[0]
        self.assertEqual(self.gui._market_cell_text(row, "#11"), "600,000")
        self.gui._market_setup_fee.set(True)
        self.gui._find_flips()
        row = self.gui._market_tree.get_children()[0]
        self.assertEqual(self.gui._market_cell_text(row, "#11"), "475,000")
        self.assertTrue(self.gui._collect_settings()["market_setup_fee"])

    def test_the_two_city_filter_groups(self) -> None:
        patcher = patch("ass_radar.relay.market_tab.MARKET_FEED", _known_feed())
        patcher.start()
        self.addCleanup(patcher.stop)
        self._reset_market_filters(min_profit=-10_000_000)
        self.gui._find_flips()
        self.assertEqual(len(self.gui._market_flips), 1)
        self.gui._market_buy_cities["Martlock"].set(False)
        self.gui._find_flips()
        self.assertEqual(self.gui._market_flips, [])
        self.assertIn("no sell offer in Martlock", self.gui._market_empty_var.get())
        self.gui._market_buy_cities["Martlock"].set(True)
        self.gui._market_sell_cities["Fort Sterling"].set(False)
        self.gui._find_flips()
        self.assertEqual(self.gui._market_flips, [])
        self.assertIn(
            "no buy order in Fort Sterling", self.gui._market_empty_var.get()
        )


if __name__ == "__main__":
    unittest.main()

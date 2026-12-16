"""Tests for the auction reply parser and its offer rows."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ass_radar.mobile_core import MarketWatch
from ass_radar.relay.market_feed import (
    SETUP_FEE_RATE,
    MarketFeed,
    flips,
    format_flip_row,
    format_offer_row,
    is_bm_order,
    is_black_market_location,
    is_city_offer,
    offer_enchantment,
    offer_tier,
    sell_city_name,
)

_OFFER = {
    "Id": 7877421753,
    "UnitPriceSilver": 44869530000,
    "DistanceFee": 0,
    "TotalPriceSilver": 44869530000,
    "Amount": 1,
    "Tier": 8,
    "IsFinished": True,
    "AuctionType": "offer",
    "HasBuyerFetched": False,
    "HasSellerFetched": False,
    "ItemTypeId": 1234,
    "Quality": 3,
    "Enchantment": 0,
    "Location": "Caerleon",
}


def _message(*objects: dict[str, object], operation: int = 81) -> dict[int, object]:
    return {0: [json.dumps(item) for item in objects], 253: operation}


class MarketFeedTests(unittest.TestCase):
    def test_an_offer_row(self) -> None:
        feed = MarketFeed()
        parsed = feed.ingest(
            "response", 1, _message(_OFFER), zone="Thetford", now_ms=1000
        )
        self.assertEqual(parsed, 1)
        offers = feed.offers()
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].location, "Caerleon")
        self.assertEqual(offers[0].operation_code, 81)
        self.assertEqual(
            format_offer_row(offers[0]),
            "T8 0.0 q3  offer  4,486,953  x1  Caerleon  [done]",
        )

    def test_a_request_row(self) -> None:
        request = dict(_OFFER, AuctionType="request", IsFinished=False)
        feed = MarketFeed()
        feed.ingest("response", 1, _message(request), zone="Thetford", now_ms=1000)
        row = format_offer_row(feed.offers()[0])
        self.assertIn("request", row)
        self.assertNotIn("[done]", row)

    def test_a_bad_json_string_is_skipped(self) -> None:
        feed = MarketFeed()
        parsed = feed.ingest(
            "response",
            1,
            {0: ["not json", '{"broken":', json.dumps(_OFFER)]},
            zone="Thetford",
            now_ms=1000,
        )
        self.assertEqual(parsed, 1)
        self.assertEqual(len(feed.offers()), 1)

    def test_the_cheapest_sell_offer_wins_for_the_same_key(self) -> None:
        feed = MarketFeed()
        feed.ingest("response", 1, _message(_OFFER), zone="Thetford", now_ms=1000)
        higher = dict(_OFFER, UnitPriceSilver=50000000000)
        feed.ingest("response", 1, _message(higher), zone="Thetford", now_ms=2000)
        offers = feed.offers()
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].unit_price_silver, 4_486_953.0)
        cheaper = dict(_OFFER, UnitPriceSilver=30000000000)
        feed.ingest("response", 1, _message(cheaper), zone="Thetford", now_ms=3000)
        offers = feed.offers()
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].unit_price_silver, 3_000_000.0)
        self.assertEqual(offers[0].seen_at_ms, 3000)

    def test_the_highest_buy_order_wins_for_the_same_key(self) -> None:
        feed = MarketFeed()
        request = dict(_OFFER, AuctionType="request", IsFinished=False)
        feed.ingest("response", 1, _message(request), zone="Thetford", now_ms=1000)
        lower = dict(request, UnitPriceSilver=40000000000)
        feed.ingest("response", 1, _message(lower), zone="Thetford", now_ms=2000)
        offers = feed.offers()
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].unit_price_silver, 4_486_953.0)
        higher = dict(request, UnitPriceSilver=60000000000)
        feed.ingest("response", 1, _message(higher), zone="Thetford", now_ms=3000)
        self.assertEqual(feed.offers()[0].unit_price_silver, 6_000_000.0)

    def test_a_record_without_a_price_is_skipped(self) -> None:
        record = {
            key: value for key, value in _OFFER.items() if key != "UnitPriceSilver"
        }
        feed = MarketFeed()
        parsed = feed.ingest(
            "response", 1, _message(record), zone="Thetford", now_ms=1000
        )
        self.assertEqual(parsed, 0)
        self.assertEqual(feed.offers(), [])

    def test_a_record_with_an_unreadable_price_is_skipped(self) -> None:
        feed = MarketFeed()
        parsed = feed.ingest(
            "response",
            1,
            _message(dict(_OFFER, UnitPriceSilver="many")),
            zone="Thetford",
            now_ms=1000,
        )
        self.assertEqual(parsed, 0)
        self.assertEqual(feed.offers(), [])

    def test_a_missing_location_uses_the_zone_and_keeps_the_code(self) -> None:
        no_location = {
            key: value for key, value in _OFFER.items() if key != "Location"
        }
        feed = MarketFeed()
        feed.ingest(
            "response", 1, _message(no_location, operation=89), zone="Thetford", now_ms=1000
        )
        offer = feed.offers()[0]
        self.assertEqual(offer.location, "Thetford")
        self.assertEqual(offer.operation_code, 89)
        self.assertIn("Thetford", format_offer_row(offer))

    def test_unit_price_silver_is_divided_by_ten_thousand(self) -> None:
        feed = MarketFeed()
        feed.ingest(
            "response",
            1,
            _message(dict(_OFFER, UnitPriceSilver=89320000)),
            zone="Thetford",
            now_ms=1000,
        )
        self.assertEqual(feed.offers()[0].unit_price_silver, 8932.0)

    def test_clear_drops_every_offer(self) -> None:
        feed = MarketFeed()
        feed.ingest("response", 1, _message(_OFFER), zone="Thetford", now_ms=1000)
        feed.clear()
        self.assertEqual(feed.offers(), [])


_GROUP = "T8_2H_SHAPESHIFTER_SET3"


def _city(
    *,
    quality: int = 5,
    enchant: int = 3,
    price: int = 44869530000,
    amount: int = 3,
    location: str | None = "Martlock",
) -> dict[str, object]:
    return {
        "Id": 1,
        "UnitPriceSilver": price,
        "Amount": amount,
        "Tier": 8,
        "IsFinished": False,
        "AuctionType": "offer",
        "ItemTypeId": f"{_GROUP}@{enchant}",
        "ItemGroupTypeId": _GROUP,
        "EnchantmentLevel": enchant,
        "QualityLevel": quality,
        "LocationId": location,
        "BuyerName": "",
    }


def _bm(
    *,
    quality: int = 5,
    enchant: int = 3,
    price: int = 52000000000,
    amount: int = 5,
) -> dict[str, object]:
    return {
        "Id": 2,
        "UnitPriceSilver": price,
        "Amount": amount,
        "Tier": 8,
        "IsFinished": False,
        "AuctionType": "request",
        "ItemTypeId": f"{_GROUP}@{enchant}",
        "ItemGroupTypeId": _GROUP,
        "EnchantmentLevel": enchant,
        "QualityLevel": quality,
        "LocationId": None,
        "BuyerName": "@BLACK_MARKET",
    }


def _city_order(
    *,
    quality: int = 5,
    enchant: int = 3,
    price: int = 52000000000,
    amount: int = 5,
    location: str | None = "Fort Sterling",
) -> dict[str, object]:
    return {
        "Id": 3,
        "UnitPriceSilver": price,
        "Amount": amount,
        "Tier": 8,
        "IsFinished": False,
        "AuctionType": "request",
        "ItemTypeId": f"{_GROUP}@{enchant}",
        "ItemGroupTypeId": _GROUP,
        "EnchantmentLevel": enchant,
        "QualityLevel": quality,
        "LocationId": location,
        "BuyerName": "Buyer",
    }


def _feed(*objects: dict[str, object], now_ms: int = 1_000_000) -> MarketFeed:
    feed = MarketFeed()
    feed.ingest(
        "response",
        1,
        {0: [json.dumps(item) for item in objects], 253: 81},
        zone="Thetford",
        now_ms=now_ms,
    )
    return feed


class FlipTests(unittest.TestCase):
    def test_a_normal_flip(self) -> None:
        feed = _feed(_city(), _bm(), now_ms=1_000_000)
        result = flips(feed.offers(), 0.08, 0, now_ms=1_000_000 + 12 * 60000)
        self.assertEqual(len(result), 1)
        flip = result[0]
        self.assertEqual(flip.size, 3)
        self.assertAlmostEqual(flip.unit_profit_silver, 297_047.0)
        self.assertAlmostEqual(flip.total_profit_silver, 891_141.0)
        self.assertEqual(flip.age_minutes, 12)
        row = format_flip_row(flip)
        self.assertIn("T8.3 SHAPESHIFTER q5", row)
        self.assertIn("buy Martlock 4,486,953", row)
        self.assertIn("sell Black Market 5,200,000", row)
        self.assertIn("profit 891,141", row)
        self.assertIn("x3", row)
        self.assertIn("(12 min)", row)

    def test_a_better_item_fills_a_lower_quality_order(self) -> None:
        feed = _feed(_city(quality=5), _bm(quality=3), now_ms=1_000_000)
        result = flips(feed.offers(), 0.08, 0, now_ms=1_000_000)
        self.assertEqual(len(result), 1)

    def test_a_city_buy_order_is_an_instant_sell_price(self) -> None:
        feed = _feed(_city(), _city_order(), now_ms=1_000_000)
        result = flips(feed.offers(), 0.08, 0, now_ms=1_000_000)
        self.assertEqual(len(result), 1)
        self.assertEqual(
            sell_city_name(result[0].sell_offer), "Fort Sterling"
        )
        self.assertAlmostEqual(result[0].unit_profit_silver, 297_047.0)

    def test_the_black_market_is_still_a_sell_side(self) -> None:
        feed = _feed(_city(), _bm(), now_ms=1_000_000)
        result = flips(feed.offers(), 0.08, 0, now_ms=1_000_000)
        self.assertEqual(len(result), 1)
        self.assertEqual(sell_city_name(result[0].sell_offer), "Black Market")

    def test_the_same_city_on_both_sides_is_skipped(self) -> None:
        feed = _feed(
            _city(location="Martlock"),
            _city_order(location="Martlock"),
            now_ms=1_000_000,
        )
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=1_000_000), [])

    def test_the_setup_fee_lowers_the_profit(self) -> None:
        feed = _feed(_city(), _bm(), now_ms=1_000_000)
        off = flips(feed.offers(), 0.08, 0, now_ms=1_000_000)[0]
        on = flips(
            feed.offers(), 0.08, 0, now_ms=1_000_000, setup_fee=True
        )[0]
        self.assertAlmostEqual(
            off.total_profit_silver - on.total_profit_silver,
            5_200_000 * SETUP_FEE_RATE * 3,
        )

    def test_the_age_uses_the_older_price(self) -> None:
        feed = MarketFeed()
        feed.ingest(
            "response", 1, _message(_city()), zone="Thetford", now_ms=1_000_000
        )
        feed.ingest(
            "response",
            1,
            _message(_bm()),
            zone="Thetford",
            now_ms=1_000_000 - 30 * 60 * 1000,
        )
        result = flips(feed.offers(), 0.08, 0, now_ms=1_000_000)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].age_minutes, 30)

    def test_a_different_enchantment_is_not_eligible(self) -> None:
        feed = _feed(_city(enchant=3), _bm(enchant=2), now_ms=1_000_000)
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=1_000_000), [])

    def test_an_order_below_the_item_quality_is_not_eligible(self) -> None:
        feed = _feed(_city(quality=3), _bm(quality=5), now_ms=1_000_000)
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=1_000_000), [])

    def test_a_negative_profit_is_kept(self) -> None:
        feed = _feed(_city(), _bm(price=40000000000), now_ms=1_000_000)
        result = flips(feed.offers(), 0.08, -10_000_000, now_ms=1_000_000)
        self.assertEqual(len(result), 1)
        self.assertLess(result[0].unit_profit_silver, 0)
        self.assertLess(result[0].total_profit_silver, 0)
        self.assertIn("-", format_flip_row(result[0]))

    def test_the_min_profit_still_cuts_a_loss(self) -> None:
        feed = _feed(_city(), _bm(price=40000000000), now_ms=1_000_000)
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=1_000_000), [])

    def test_the_tax_rate_changes_the_profit(self) -> None:
        feed = _feed(_city(), _bm(), now_ms=1_000_000)
        high = flips(feed.offers(), 0.08, 0, now_ms=1_000_000)[0]
        low = flips(feed.offers(), 0.04, 0, now_ms=1_000_000)[0]
        self.assertGreater(low.total_profit_silver, high.total_profit_silver)
        self.assertAlmostEqual(low.unit_profit_silver, 505_047.0)

    def test_a_size_of_zero_is_skipped(self) -> None:
        feed = _feed(_city(amount=0), _bm(), now_ms=1_000_000)
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=1_000_000), [])

    def test_a_total_below_the_min_profit_is_skipped(self) -> None:
        feed = _feed(_city(), _bm(), now_ms=1_000_000)
        self.assertEqual(
            flips(feed.offers(), 0.08, 900_000, now_ms=1_000_000), []
        )
        self.assertEqual(
            len(flips(feed.offers(), 0.08, 800_000, now_ms=1_000_000)), 1
        )

    def test_a_price_older_than_twenty_four_hours_is_ignored(self) -> None:
        feed = _feed(_city(), _bm(), now_ms=1_000_000)
        old = 1_000_000 + 25 * 60 * 60 * 1000
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=old), [])

    def test_the_max_age_limit_applies_to_both_prices(self) -> None:
        now = 1_000_000 + 180 * 60_000
        feed = MarketFeed()
        feed.ingest(
            "response", 1, _message(_city()), zone="Thetford", now_ms=1_000_000
        )
        feed.ingest(
            "response",
            1,
            _message(_bm()),
            zone="Thetford",
            now_ms=1_000_000 + 120 * 60_000,
        )
        self.assertEqual(
            flips(feed.offers(), 0.08, 0, now_ms=now, max_age_minutes=150), []
        )
        self.assertEqual(
            len(flips(feed.offers(), 0.08, 0, now_ms=now, max_age_minutes=1440)),
            1,
        )
        other = MarketFeed()
        other.ingest(
            "response",
            1,
            _message(_city()),
            zone="Thetford",
            now_ms=1_000_000 + 120 * 60_000,
        )
        other.ingest(
            "response", 1, _message(_bm()), zone="Thetford", now_ms=1_000_000
        )
        self.assertEqual(
            flips(other.offers(), 0.08, 0, now_ms=now, max_age_minutes=150), []
        )

    def test_a_finished_sell_offer_is_not_a_flip(self) -> None:
        feed = _feed(dict(_city(), IsFinished=True), _bm(), now_ms=1_000_000)
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=1_000_000), [])

    def test_a_finished_buy_order_is_not_a_flip(self) -> None:
        feed = _feed(_city(), dict(_bm(), IsFinished=True), now_ms=1_000_000)
        self.assertEqual(flips(feed.offers(), 0.08, 0, now_ms=1_000_000), [])

    def test_a_bad_prices_file_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            path.write_text("not json", encoding="utf-8")
            feed = MarketFeed()
            self.assertEqual(feed.load(path), 0)
            self.assertEqual(feed.offers(), [])

    def test_a_failed_save_keeps_the_old_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            path.write_text('[{"old": true}]', encoding="utf-8")
            feed = _feed(_city(), now_ms=1_000_000)
            with patch(
                "ass_radar.relay.market_feed.json.dump",
                side_effect=OSError("disk full"),
            ):
                self.assertFalse(feed.save(path))
            self.assertEqual(path.read_text(encoding="utf-8"), '[{"old": true}]')
            self.assertEqual(
                sorted(item.name for item in Path(tmp).iterdir()), ["prices.json"]
            )

    def test_prices_survive_a_save_and_load(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            feed = _feed(_city(), _bm(), now_ms=1_000_000)
            self.assertTrue(feed.save(path))
            loaded = MarketFeed()
            self.assertEqual(loaded.load(path, now_ms=1_000_000), 2)
            self.assertAlmostEqual(loaded.offers()[0].unit_price_silver, 4_486_953.0)

    def test_load_keeps_a_record_until_the_longest_max_age(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            feed = _feed(_city(), now_ms=1_000_000)
            self.assertTrue(feed.save(path))
            day_and_hour = 1_000_000 + 25 * 60 * 60 * 1000
            self.assertEqual(MarketFeed().load(path, now_ms=day_and_hour), 1)
            week_and_a_day = 1_000_000 + 8 * 24 * 60 * 60 * 1000
            self.assertEqual(MarketFeed().load(path, now_ms=week_and_a_day), 0)


class LocationTests(unittest.TestCase):
    def test_a_null_location_in_the_black_market_zone_is_named(self) -> None:
        record = dict(_OFFER, AuctionType="request", BuyerName="@BLACK_MARKET")
        record.pop("Location", None)
        record["LocationId"] = None
        feed = MarketFeed()
        feed.ingest(
            "response", 1, _message(record), zone="Black Market", now_ms=1000
        )
        offer = feed.offers()[0]
        self.assertEqual(offer.location, "Black Market")
        self.assertTrue(is_black_market_location(offer.location))
        self.assertTrue(is_bm_order(offer))
        self.assertFalse(is_city_offer(offer))

    def test_a_city_offer_in_the_black_market_zone_is_not_a_city_offer(self) -> None:
        city = _city(location=None)
        feed = MarketFeed()
        feed.ingest(
            "response", 1, _message(city), zone="Black Market", now_ms=1_000_000
        )
        offer = feed.offers()[0]
        self.assertEqual(offer.location, "Black Market")
        self.assertFalse(is_city_offer(offer))

    def test_the_two_sides_do_not_pair_in_the_black_market_zone(self) -> None:
        city = _city(location=None)
        feed = MarketFeed()
        feed.ingest(
            "response",
            1,
            _message(city, _bm()),
            zone="Black Market",
            now_ms=1_000_000,
        )
        self.assertEqual(
            flips(feed.offers(), 0.08, -10_000_000, now_ms=1_000_000), []
        )

    def test_a_city_offer_in_a_city_zone_pairs_with_the_black_market(self) -> None:
        city = _city(location=None)
        feed = MarketFeed()
        feed.ingest(
            "response", 1, _message(city, _bm()), zone="Thetford", now_ms=1_000_000
        )
        result = flips(feed.offers(), 0.08, -10_000_000, now_ms=1_000_000)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].city_offer.location, "Thetford")

    def test_a_city_offer_without_a_group_matches_the_black_market(self) -> None:
        city = _city()
        city.pop("ItemGroupTypeId", None)
        feed = _feed(city, _bm(), now_ms=1_000_000)
        result = flips(feed.offers(), 0.08, -10_000_000, now_ms=1_000_000)
        self.assertEqual(len(result), 1)


class OfferFieldTests(unittest.TestCase):
    def test_the_tier_and_enchantment_fall_back_to_the_id(self) -> None:
        city = _city()
        city.pop("Tier", None)
        city.pop("EnchantmentLevel", None)
        feed = _feed(city, now_ms=1_000_000)
        offer = feed.offers()[0]
        self.assertEqual(offer_tier(offer), 8)
        self.assertEqual(offer_enchantment(offer), 3)

    def test_a_missing_tier_and_enchantment_show_none(self) -> None:
        city = _city()
        city.pop("Tier", None)
        city.pop("EnchantmentLevel", None)
        city.pop("ItemGroupTypeId", None)
        city["ItemTypeId"] = "1234"
        feed = _feed(city, now_ms=1_000_000)
        offer = feed.offers()[0]
        self.assertIsNone(offer_tier(offer))
        self.assertIsNone(offer_enchantment(offer))


class RealMarketTests(unittest.TestCase):
    def test_the_real_thetford_pair_is_a_flip(self) -> None:
        now = 1_760_000_000_000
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
            "response", 1, _message(city, bm), zone="Thetford", now_ms=now
        )
        result = flips(feed.offers(), 0.04, -10_000_000, now_ms=now)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].bm_offer.item_id, 21545)
        self.assertEqual(result[0].city_offer.location, "Thetford")
        self.assertGreater(result[0].unit_profit_silver, 0)


class AuctionDumpTests(unittest.TestCase):
    def test_the_first_auction_object_writes_its_keys_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "market-dump.log"
            watch = MarketWatch(
                log=lambda _line: None,
                log_codes=lambda _line: None,
                dump_path=dump,
            )
            watch.set_enabled(True)
            watch.observe("response", 1, _message(_OFFER), zone="Thetford")
            watch.observe("response", 1, _message(_OFFER), zone="Thetford")
            watch.set_enabled(False)
            text = dump.read_text(encoding="utf-8")
        self.assertEqual(text.count("auction keys:"), 1)
        self.assertIn("auction keys: Id, UnitPriceSilver", text)
        self.assertIn("auction object: {", text)
        self.assertIn("ItemTypeId", text)


if __name__ == "__main__":
    unittest.main()

"""Parse live auction replies, store offers and compute Black Market flips.

The game sends an auction reply as one Photon response. Parameter ``0`` holds a
list of JSON strings, one string per auction slot. This module turns each string
into a :class:`MarketOffer`, keeps the newest record per key, and exposes the
list to the window.

A flip is: buy a city sell offer, then sell the item into a buy order in another
city or in the Black Market. The game stores prices in silver x10000, so every
stored price is ``UnitPriceSilver / 10000``. Selling into a buy order costs the
sales tax, and an optional 2.5% setup fee when you place your own sell order.
Buying from a sell offer costs the listed price only.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_MAX_OFFERS = 5000
_MAX_STRINGS = 500
_PRICE_DIVISOR = 10000.0
_MAX_AGE_MS = 24 * 60 * 60 * 1000
# The longest limit that the MARKET tab can ask for (7 days). A saved price
# stays on disk until the tab applies its own limit.
_MAX_SAVED_AGE_MS = 7 * _MAX_AGE_MS
SETUP_FEE_RATE = 0.025
_BLACK_MARKET_LOCATIONS = frozenset({'black market', 'blackmarket', 'bm'})
_ENCHANT_SUFFIX = re.compile(r'@\d+$')
# Market and portal zone names and their map ids, mapped to the plain city name.
_CITY_ALIASES = {
    'thetford': 'Thetford',
    'thetford market': 'Thetford',
    'thetford portal': 'Thetford',
    '0000': 'Thetford',
    '0007': 'Thetford',
    '0301': 'Thetford',
    'lymhurst': 'Lymhurst',
    'lymhurst market': 'Lymhurst',
    'lymhurst portal': 'Lymhurst',
    '1000': 'Lymhurst',
    '1002': 'Lymhurst',
    '1301': 'Lymhurst',
    'bridgewatch': 'Bridgewatch',
    'bridgewatch market': 'Bridgewatch',
    'bridgewatch portal': 'Bridgewatch',
    '2000': 'Bridgewatch',
    '2004': 'Bridgewatch',
    '2301': 'Bridgewatch',
    'caerleon': 'Caerleon',
    'caerleon market': 'Caerleon',
    'caerleon auction2': 'Caerleon',
    '3003': 'Caerleon',
    '3005': 'Caerleon',
    '3013 auction2': 'Caerleon',
    'martlock': 'Martlock',
    'martlock market': 'Martlock',
    'martlock portal': 'Martlock',
    '3004': 'Martlock',
    '3008': 'Martlock',
    '3301': 'Martlock',
    'fort sterling': 'Fort Sterling',
    'fort sterling market': 'Fort Sterling',
    'fort sterling portal': 'Fort Sterling',
    '4000': 'Fort Sterling',
    '4002': 'Fort Sterling',
    '4301': 'Fort Sterling',
}
_AUCTION_KEYS = ('UnitPriceSilver', 'AuctionType', 'ItemTypeId', 'Id')
_LOCATION_KEYS = (
    'Location',
    'City',
    'Market',
    'MarketLocation',
    'MarketName',
    'LocationId',
    'Settlement',
    'Cluster',
    'Zone',
)
_ITEM_KEYS = ('ItemTypeId', 'ItemId', 'Item', 'TypeId', 'ItemType')
_ID_KEYS = ('Id', 'AuctionId', 'OfferId')
_TIER_KEYS = ('Tier', 'ItemTier')
_ENCHANT_KEYS = ('EnchantmentLevel', 'Enchantment', 'Enchant', 'EnchantLevel')
_QUALITY_KEYS = ('QualityLevel', 'Quality')
_AMOUNT_KEYS = ('Amount', 'Quantity')
_FINISHED_KEYS = ('IsFinished', 'Finished')

MARKET_PRICES_PATH = Path.home() / '.ass_radar' / 'market_prices.json'


@dataclass(frozen=True, slots=True)
class MarketOffer:
    """One parsed auction slot."""

    item_id: int | None
    item_type_id: str | None
    item_group_type_id: str | None
    tier: int | None
    enchantment: int | None
    quality: int | None
    unit_price_silver: float
    amount: int
    side: str
    finished: bool
    location: str | None
    buyer_name: str | None
    seller_name: str | None
    operation_code: int | None
    seen_at_ms: int
    sequence: int
    fields: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> tuple[Any, ...]:
        """Return the item, quality, enchantment, side and city of one slot."""
        item = _strip_enchant_suffix(self.item_group_type_id or self.item_type_id)
        return (item, self.quality, self.enchantment, self.side, self.location)

    def is_better_than(self, other: "MarketOffer") -> bool:
        """Return True when this record should replace ``other`` for the key.

        A sell offer keeps the cheapest price and a buy order keeps the
        highest price. On a tie the newer record wins, so its age is fresh.
        """
        if self.side == "offer":
            return self.unit_price_silver <= other.unit_price_silver
        if self.side == "request":
            return self.unit_price_silver >= other.unit_price_silver
        return self.seen_at_ms >= other.seen_at_ms


@dataclass(frozen=True, slots=True)
class MarketFlip:
    """One city sell offer paired with a buy order in another city."""

    city_offer: MarketOffer
    sell_offer: MarketOffer
    size: int
    unit_profit_silver: float
    total_profit_silver: float
    age_minutes: int

    @property
    def bm_offer(self) -> MarketOffer:
        """Return the sell side under its old Black Market name."""
        return self.sell_offer


class MarketFeed:
    """In-memory store of the best auction offer per item slot."""

    def __init__(self, *, limit: int = _MAX_OFFERS) -> None:
        self._limit = max(1, int(limit))
        self._offers: dict[tuple[Any, ...], MarketOffer] = {}
        self._lock = threading.RLock()
        self._sequence = 0

    def ingest(
        self,
        kind: object,
        code: object,
        parameters: object,
        *,
        zone: str | None = None,
        now_ms: int | None = None,
    ) -> int:
        """Parse every auction string in one message and return the count."""
        if not isinstance(parameters, Mapping):
            return 0
        operation_code = _first_int_value(_parameter(parameters, 253))
        stamp = _now_ms(now_ms)
        parsed = 0
        for text in auction_strings(parameters):
            with self._lock:
                self._sequence += 1
                sequence = self._sequence
            offer = _parse_offer(
                text,
                operation_code=operation_code,
                zone=zone,
                now_ms=stamp,
                sequence=sequence,
            )
            if offer is None:
                continue
            with self._lock:
                stored = self._offers.get(offer.key)
                if stored is None or offer.is_better_than(stored):
                    self._offers[offer.key] = offer
                    self._trim_locked()
            parsed += 1
        return parsed

    def offers(self) -> list[MarketOffer]:
        """Return the stored offers, oldest first, so the newest is last."""
        with self._lock:
            return sorted(
                self._offers.values(),
                key=lambda offer: (offer.seen_at_ms, offer.sequence),
            )

    def clear(self) -> None:
        """Drop every stored offer."""
        with self._lock:
            self._offers.clear()

    def save(self, path: Path | None = None) -> bool:
        """Write every stored offer to a JSON file.

        The data goes to a temp file in the same folder and then replaces the
        target, so a failed write never leaves a half file behind.
        """
        target = path if path is not None else MARKET_PRICES_PATH
        with self._lock:
            data = [asdict(offer) for offer in self._offers.values()]
        temp = target.with_name(target.name + ".tmp")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with temp.open('w', encoding='utf-8') as handle:
                json.dump(data, handle, ensure_ascii=False, default=str)
            os.replace(temp, target)
        except (OSError, TypeError, ValueError):
            try:
                temp.unlink()
            except OSError:
                pass
            return False
        return True

    def load(self, path: Path | None = None, *, now_ms: int | None = None) -> int:
        """Load stored offers, drop records older than 7 days, and return the count."""
        target = path if path is not None else MARKET_PRICES_PATH
        try:
            with target.open('r', encoding='utf-8') as handle:
                raw = json.load(handle)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return 0
        if not isinstance(raw, list):
            return 0
        now = _now_ms(now_ms)
        loaded: dict[tuple[Any, ...], MarketOffer] = {}
        for entry in raw[: self._limit]:
            offer = _offer_from_dict(entry, now)
            if offer is None:
                continue
            stored = loaded.get(offer.key)
            if stored is None or offer.is_better_than(stored):
                loaded[offer.key] = offer
        with self._lock:
            self._offers = loaded
        return len(loaded)

    def _trim_locked(self) -> None:
        if len(self._offers) <= self._limit:
            return
        oldest = min(
            self._offers,
            key=lambda key: (
                self._offers[key].seen_at_ms,
                self._offers[key].sequence,
            ),
        )
        del self._offers[oldest]


def flips(
    offers: list[MarketOffer],
    tax_rate: float,
    min_profit: float,
    *,
    now_ms: int | None = None,
    setup_fee: bool = False,
    max_age_minutes: int | None = None,
) -> list[MarketFlip]:
    """Return the flips sorted by total profit, highest first.

    ``tax_rate`` is a fraction: 0.08 is 8%. Any buy order of quality Q accepts
    quality Q or better, so a city item of quality q uses the best order with
    ``QualityLevel <= q``. The buy and sell cities must differ. ``setup_fee``
    adds the 2.5% sell-order setup fee. ``max_age_minutes`` limits the age of
    both prices; the default is 24 h. A finished record is never used.
    """
    now = _now_ms(now_ms)
    if max_age_minutes is None:
        max_age_ms = _MAX_AGE_MS
    else:
        max_age_ms = max(1, int(max_age_minutes)) * 60_000
    cutoff = now - max_age_ms
    buy_orders = [
        offer
        for offer in offers
        if is_buy_order(offer) and not offer.finished and offer.seen_at_ms >= cutoff
    ]
    result: list[MarketFlip] = []
    fee = SETUP_FEE_RATE if setup_fee else 0.0
    for city in offers:
        if not is_city_offer(city) or city.finished or city.seen_at_ms < cutoff:
            continue
        buy_city = city.location
        best: MarketOffer | None = None
        for order in buy_orders:
            if item_key(city) != item_key(order):
                continue
            if offer_enchantment(city) != offer_enchantment(order):
                continue
            if (order.quality or 0) > (city.quality or 0):
                continue
            if buy_city is not None and sell_city_name(order) == buy_city:
                continue
            if best is None or order.unit_price_silver > best.unit_price_silver:
                best = order
        if best is None:
            continue
        size = min(city.amount, best.amount)
        if size <= 0:
            continue
        unit = (
            best.unit_price_silver * (1.0 - tax_rate - fee)
            - city.unit_price_silver
        )
        total = unit * size
        if total < min_profit:
            continue
        oldest = min(city.seen_at_ms, best.seen_at_ms)
        age = max(0, (now - oldest) // 60000)
        result.append(
            MarketFlip(
                city_offer=city,
                sell_offer=best,
                size=size,
                unit_profit_silver=unit,
                total_profit_silver=total,
                age_minutes=int(age),
            )
        )
    result.sort(key=lambda flip: flip.total_profit_silver, reverse=True)
    return result


def format_offer_row(offer: MarketOffer) -> str:
    """Return one fixed-width offer row for the MARKET card."""
    tier = f'T{offer.tier}' if offer.tier is not None else 'T?'
    enchant = f'{float(offer.enchantment or 0):.1f}'
    quality = f'q{offer.quality}' if offer.quality is not None else 'q?'
    side = offer.side or '?'
    price = f'{offer.unit_price_silver:,.0f}'
    amount = f'x{offer.amount}'
    if offer.location:
        location = offer.location
    elif offer.operation_code is not None:
        location = f'op{offer.operation_code}'
    else:
        location = '?'
    done = '  [done]' if offer.finished else ''
    return f'{tier} {enchant} {quality}  {side}  {price}  {amount}  {location}{done}'


def format_flip_row(flip: MarketFlip) -> str:
    """Return one fixed-width flip row for the FLIPS card."""
    city = flip.city_offer
    tier = f'T{city.tier}' if city.tier is not None else 'T?'
    enchant = city.enchantment if city.enchantment is not None else 0
    name = short_item_name(city.item_group_type_id or city.item_type_id)
    quality = f'q{city.quality}' if city.quality is not None else 'q?'
    buy_location = city.location or '?'
    city_price = f'{city.unit_price_silver:,.0f}'
    sell_location = sell_city_name(flip.sell_offer) or '?'
    sell_price = f'{flip.sell_offer.unit_price_silver:,.0f}'
    profit = f'{flip.total_profit_silver:,.0f}'
    return (
        f'{tier}.{enchant} {name} {quality}  '
        f'buy {buy_location} {city_price}  '
        f'sell {sell_location} {sell_price}  '
        f'profit {profit}  '
        f'x{flip.size}  ({flip.age_minutes} min)'
    )


def short_item_name(item_group: str | None) -> str:
    """Return a short item name from an item group id."""
    if not isinstance(item_group, str) or not item_group:
        return '?'
    name = re.sub(r'^T\d+_', '', item_group)
    name = re.sub(r'^(1H|2H|MAIN|OFF|ARMOR|HEAD|CHEST|SHOES|CAPE|BAG)_', '', name)
    name = re.sub(r'@\d+$', '', name)
    name = re.sub(r'_SET\d+$', '', name)
    name = name.replace('_', ' ').strip()
    return name or '?'


def auction_strings(parameters: object) -> list[str]:
    """Return the JSON object strings inside one message payload."""
    if not isinstance(parameters, Mapping):
        return []
    texts: list[str] = []
    for value in parameters.values():
        if isinstance(value, str):
            if _looks_like_object(value):
                texts.append(value)
        elif isinstance(value, list):
            for item in value[:_MAX_STRINGS]:
                if isinstance(item, str) and _looks_like_object(item):
                    texts.append(item)
    return texts[:_MAX_STRINGS]


def first_auction_object(parameters: object) -> dict[str, Any] | None:
    """Return the first auction object in one message, or ``None``."""
    for text in auction_strings(parameters):
        data = _load_object(text)
        if data is not None:
            return data
    return None


def _parse_offer(
    text: str,
    *,
    operation_code: int | None,
    zone: str | None,
    now_ms: int,
    sequence: int,
) -> MarketOffer | None:
    """Turn one JSON string into an offer, or ``None`` when it is not one."""
    data = _load_object(text)
    if data is None:
        return None
    location = _first_text(data, _LOCATION_KEYS)
    if not location and isinstance(zone, str) and zone:
        location = zone
    location = _normalize_location(location)
    price = _first_number(data, ('UnitPriceSilver',))
    if price is None:
        return None
    amount = _first_int(data, _AMOUNT_KEYS)
    return MarketOffer(
        item_id=_first_int(data, _ID_KEYS),
        item_type_id=_first_text(data, _ITEM_KEYS),
        item_group_type_id=_strip_enchant_suffix(
            _first_text(data, ('ItemGroupTypeId',))
        ),
        tier=_first_int(data, _TIER_KEYS),
        enchantment=_first_int(data, _ENCHANT_KEYS),
        quality=_first_int(data, _QUALITY_KEYS),
        unit_price_silver=price / _PRICE_DIVISOR,
        amount=1 if amount is None else amount,
        side=_first_text(data, ('AuctionType',)) or '',
        finished=_first_bool(data, _FINISHED_KEYS),
        location=location,
        buyer_name=_first_text(data, ('BuyerName',)),
        seller_name=_first_text(data, ('SellerName',)),
        operation_code=operation_code,
        seen_at_ms=now_ms,
        sequence=sequence,
        fields=dict(data),
    )


def _offer_from_dict(entry: object, now: int) -> MarketOffer | None:
    """Rebuild one offer from a saved record, or ``None`` when it is bad."""
    if not isinstance(entry, dict):
        return None
    seen = entry.get('seen_at_ms')
    if not isinstance(seen, int) or isinstance(seen, bool):
        return None
    if now - seen >= _MAX_SAVED_AGE_MS:
        return None
    unit = entry.get('unit_price_silver')
    if isinstance(unit, bool) or not isinstance(unit, (int, float)):
        return None
    unit = float(unit)
    if not math.isfinite(unit):
        return None
    amount = _opt_int(entry.get('amount'))
    fields = entry.get('fields')
    return MarketOffer(
        item_id=_opt_int(entry.get('item_id')),
        item_type_id=_opt_str(entry.get('item_type_id')),
        item_group_type_id=_strip_enchant_suffix(
            _opt_str(entry.get('item_group_type_id'))
        ),
        tier=_opt_int(entry.get('tier')),
        enchantment=_opt_int(entry.get('enchantment')),
        quality=_opt_int(entry.get('quality')),
        unit_price_silver=unit,
        amount=1 if amount is None else amount,
        side=_opt_str(entry.get('side')) or '',
        finished=bool(entry.get('finished')) if isinstance(entry.get('finished'), bool) else False,
        location=_normalize_location(_opt_str(entry.get('location'))),
        buyer_name=_opt_str(entry.get('buyer_name')),
        seller_name=_opt_str(entry.get('seller_name')),
        operation_code=_opt_int(entry.get('operation_code')),
        seen_at_ms=seen,
        sequence=_opt_int(entry.get('sequence')) or 0,
        fields=dict(fields) if isinstance(fields, dict) else {},
    )


def is_black_market_location(value: object) -> bool:
    """Say whether a location name is the Black Market zone."""
    if not isinstance(value, str):
        return False
    text = re.sub(r"[\s_\-]+", " ", value).strip().casefold()
    return text in _BLACK_MARKET_LOCATIONS


def city_name(value: object) -> str | None:
    """Return the plain city name for a zone name, market name or map id."""
    if not isinstance(value, str) or not value:
        return value if isinstance(value, str) else None
    text = re.sub(r"[\s_\-]+", " ", value).strip().casefold()
    if text in _BLACK_MARKET_LOCATIONS:
        return 'Black Market'
    return _CITY_ALIASES.get(text, value)


def _normalize_location(value: str | None) -> str | None:
    """Store a plain city name, so the city filter can match it."""
    if not isinstance(value, str) or not value:
        return value
    return city_name(value)


def _strip_enchant_suffix(value: str | None) -> str | None:
    """Drop an ``@3`` style suffix, so both sides use the same group key."""
    if isinstance(value, str):
        return _ENCHANT_SUFFIX.sub('', value)
    return value


def is_bm_order(offer: MarketOffer) -> bool:
    """Say whether one record is a Black Market buy order."""
    name = offer.buyer_name
    return isinstance(name, str) and name.strip().casefold() == '@black_market'


def is_city_offer(offer: MarketOffer) -> bool:
    """Say whether one record is a city sell offer."""
    return (
        offer.side == 'offer'
        and not is_bm_order(offer)
        and not is_black_market_location(offer.location)
    )


def is_buy_order(offer: MarketOffer) -> bool:
    """Say whether one record is a buy order, in a city or the Black Market."""
    return offer.side == 'request'


def item_key(offer: MarketOffer) -> str | None:
    """Return the group key, with any enchantment suffix removed."""
    return _strip_enchant_suffix(offer.item_group_type_id or offer.item_type_id)


def sell_city_name(offer: MarketOffer) -> str | None:
    """Return the sell city, and name the Black Market explicitly."""
    if is_bm_order(offer):
        return 'Black Market'
    return offer.location


def offer_tier(offer: MarketOffer) -> int | None:
    """Return the tier field, or read it from the ``T<n>_`` id prefix."""
    if offer.tier is not None:
        return offer.tier
    item = offer.item_group_type_id or offer.item_type_id
    if isinstance(item, str):
        match = re.match(r'^T(\d+)_', item)
        if match is not None:
            return int(match.group(1))
    return None


def offer_enchantment(offer: MarketOffer) -> int | None:
    """Return the enchantment field, or read it from the ``@<n>`` suffix."""
    if offer.enchantment is not None:
        return offer.enchantment
    for value in (offer.item_type_id, offer.item_group_type_id):
        if isinstance(value, str):
            match = _ENCHANT_SUFFIX.search(value)
            if match is not None:
                return int(match.group(0)[1:])
    return None


def _load_object(text: object) -> dict[str, Any] | None:
    """Parse one JSON object that looks like an auction slot."""
    if not isinstance(text, str):
        return None
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not any(key in data for key in _AUCTION_KEYS):
        return None
    return data


def _looks_like_object(text: str) -> bool:
    return text.lstrip().startswith('{')


def _parameter(parameters: Mapping[Any, Any], key: int) -> Any:
    if key in parameters:
        return parameters[key]
    return parameters.get(str(key))


def _opt_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _opt_str(value: object) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _first_int_value(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _first_int(data: Mapping[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        value = data.get(key)
        result = _first_int_value(value)
        if result is not None:
            return result
    return None


def _first_number(data: Mapping[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            number = float(value)
            if math.isfinite(number):
                return number
        elif isinstance(value, str):
            try:
                number = float(value)
            except ValueError:
                continue
            if math.isfinite(number):
                return number
    return None


def _first_text(data: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
    return None


def _first_bool(data: Mapping[str, Any], keys: tuple[str, ...]) -> bool:
    for key in keys:
        value = data.get(key)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() == 'true'
    return False


def _now_ms(now_ms: int | None) -> int:
    if isinstance(now_ms, int) and not isinstance(now_ms, bool):
        return now_ms
    return int(time.time() * 1000)


MARKET_FEED = MarketFeed()

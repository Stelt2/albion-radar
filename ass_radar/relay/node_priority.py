"""Node type priority order and smart scoring for the next-node pick.

The auto move picks one node at a time. The saved type order lets the user put
one node type before another. The order decides between types, and the score
decides inside one type, so the tier choice of the app still applies: the caller
removes the nodes that the tier choice does not allow before it calls
:func:`pick_node`.

The smart pick scores each allowed node with the real walk distance and walk
time from the route that the app computes, a bonus for a nearby group of good
nodes, and penalties for danger: mobs near the node, a red or restricted zone,
and places where defense was triggered or the character died recently. On an
equal score it prefers more charges, then a higher tier and enchantment.

This module is pure. It opens no window, uses no network and reads no file.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

# The node type names the app uses, in the order the GUI lists them.
NODE_TYPES = ("fiber", "hide", "log", "ore", "rock")

# Today's order: no type comes first, so the nearest node of any type wins.
DEFAULT_NODE_ORDER: tuple[str, ...] = ()

# The settings key that holds the saved order.
NODE_ORDER_SETTING = "node_order"

# The settings key that holds the switch that prefers a higher tier.
PREFER_HIGHER_TIER_SETTING = "prefer_higher_tier"

# The settings key that holds the charge limit of a picked node.
MIN_NODE_AMOUNT_SETTING = "min_node_amount"

# The charge limit unless the user sets another one.
DEFAULT_MIN_NODE_AMOUNT = 4

# The charge limit the number box allows.
MIN_NODE_AMOUNT_MIN = 0
MIN_NODE_AMOUNT_MAX = 50

# Smart node pick weights. The score is a walk cost: a low score wins. One map
# unit of route distance costs ROUTE_DISTANCE_WEIGHT and one second of walk
# costs ROUTE_TIME_WEIGHT. The default walk speed is the rough value that the
# GUI already shows in its walk time estimate.
ROUTE_DISTANCE_WEIGHT = 1.0
ROUTE_TIME_WEIGHT = 2.0
DEFAULT_WALK_UNITS_PER_SECOND = 8.0

# Nearby group: a node with other allowed nodes close to it gets a small cost
# bonus, so the bot stays in a small group of good nodes for one trip instead of
# crossing the map for one node. The bonus is capped, so a large field does not
# hide a long walk.
GROUP_RADIUS_UNITS = 12.0
GROUP_NEIGHBOR_BONUS = 18.0
GROUP_MAX_NEIGHBORS = 2

# Danger: a mob within this radius adds a cost penalty, so the bot picks a safe
# node when a good one exists. The radius matches the avoid-mob route reach.
MOB_DANGER_RADIUS_UNITS = 12.5
MOB_DANGER_PENALTY = 25.0

# A red or restricted zone (red or black PvP, or a corrupted or hardcore zone)
# adds a fixed penalty. Every node in the same zone gets the same value, so the
# rule only changes the choice when a node carries its own zone data.
RED_ZONE_PENALTY = 30.0
DANGEROUS_PVP_TYPES = ("red", "black", "restricted")
RESTRICTED_ZONE_MARKERS = ("CORRUPTED", "HARDCORE")

# Recent danger memory: after defense starts, or after a death, every node
# close to that place gets a penalty for a few minutes.
DANGER_MEMORY_SECONDS = 180.0
DANGER_MEMORY_RADIUS_UNITS = 30.0
DANGER_MEMORY_PENALTY = 60.0
DANGER_MEMORY_MAX_SPOTS = 200

# Recent node memory: a node that was just picked or finished stays out of the
# next pick for this cooldown, unless it is the only node in view.
RECENT_NODE_COOLDOWN_SECONDS = 120.0


def normalize_node_order(value: object) -> list[str]:
    """Return a clean order from a saved or typed value.

    ``value`` is a list of names, or a string with names split by commas. A
    missing or bad value gives today's order (an empty list). A name that is not
    a node type is dropped, and the other names are kept. A name that is repeated
    is kept once, at its first place.
    """
    if isinstance(value, str):
        items: Iterable[object] = value.split(",")
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        return list(DEFAULT_NODE_ORDER)
    order: list[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        name = item.strip().lower()
        if name in NODE_TYPES and name not in order:
            order.append(name)
    return order


def node_order_from_settings(data: object) -> list[str]:
    """Return the order saved in a settings dict, or today's order.

    A settings dict that is missing, or that holds no clean name, gives today's
    order. A bad settings file gives an empty dict from the settings loader, so
    it also gives today's order and the app does not crash.
    """
    if not isinstance(data, Mapping):
        return list(DEFAULT_NODE_ORDER)
    return normalize_node_order(data.get(NODE_ORDER_SETTING))


def normalize_prefer_higher_tier(value: object) -> bool:
    """Return the tier switch from a saved or typed value.

    Only the JSON value ``true`` turns the switch on. A missing or bad value
    gives ``False``, so the pick keeps today's nearest node.
    """
    return value is True


def prefer_higher_tier_from_settings(data: object) -> bool:
    """Return the tier switch saved in a settings dict, or ``False``."""
    if not isinstance(data, Mapping):
        return False
    return normalize_prefer_higher_tier(data.get(PREFER_HIGHER_TIER_SETTING))


def normalize_min_node_amount(value: object) -> int:
    """Return a whole charge limit from 0 to 50.

    A missing or bad value gives the default, 4. A number above the top or
    below 0 is clamped, so a bad settings file never stops the pick.
    """
    if isinstance(value, bool):
        return DEFAULT_MIN_NODE_AMOUNT
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_MIN_NODE_AMOUNT
    return max(MIN_NODE_AMOUNT_MIN, min(MIN_NODE_AMOUNT_MAX, number))


def min_node_amount_from_settings(data: object) -> int:
    """Return the charge limit saved in a settings dict, or the default."""
    if not isinstance(data, Mapping):
        return DEFAULT_MIN_NODE_AMOUNT
    return normalize_min_node_amount(data.get(MIN_NODE_AMOUNT_SETTING))


def node_charge_count(node: object) -> int | None:
    """Return the charges left on a node, or ``None`` when the feed gives none.

    Only the ``amount`` field is read. A missing field, a bool or a bad value
    gives ``None``, so such a node is never skipped for its charges.
    """
    if not isinstance(node, Mapping):
        return None
    value = node.get("amount")
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return int(value)
        except (ValueError, OverflowError):
            return None
    return None


def node_is_skipped_by_amount(node: object, minimum: object) -> bool:
    """Say whether a node has no more charges than ``minimum``.

    A node without a charge count is not skipped. With ``minimum`` at 0, only a
    node that reports 0 charges is skipped.
    """
    amount = node_charge_count(node)
    if amount is None:
        return False
    return amount <= normalize_min_node_amount(minimum)


def node_tier_allowed(
    node: Mapping[str, Any], ticked_tiers: Mapping[str, Iterable[int]] | None
) -> bool:
    """Return True when the node tier passes the ticked tiers.

    A node shown as T4.1 has base tier 4 and enchantment 1, so the T4 box
    matches it and the enchant boxes pick the ``.1`` part. A type with no
    ticked tier allows every tier of that type.
    """
    if not ticked_tiers:
        return True
    chosen = ticked_tiers.get(str(node.get("type")))
    if not chosen:
        return True
    try:
        tier: int | None = int(node.get("tier"))
    except (TypeError, ValueError):
        tier = None
    return tier is None or tier in {int(value) for value in chosen}


def node_enchant_allowed(
    node: Mapping[str, Any], ticked_enchants: Iterable[int] | None
) -> bool:
    """Return True when the node enchantment passes the ticked enchants.

    No ticked enchantment allows every enchantment, base nodes included.
    """
    allowed = set()
    for value in ticked_enchants or ():
        try:
            allowed.add(int(value))
        except (TypeError, ValueError):
            continue
    if not allowed:
        return True
    try:
        enchant = int(node.get("enchantment") or 0)
    except (TypeError, ValueError):
        enchant = 0
    return enchant in allowed


def filter_nodes(
    nodes: Iterable[object] | None,
    *,
    allowed_types: Iterable[str] | None = None,
    ticked_tiers: Mapping[str, Iterable[int]] | None = None,
    ticked_enchants: Iterable[int] | None = None,
    min_amount: object = None,
) -> list[Mapping[str, Any]]:
    """Return the resource nodes that pass the shared node filter.

    The same filter is used by the GUI list, the route target and every node
    pick: the node type selection, the tier ticks, the enchantment ticks and
    the charge limit ``min_amount``. ``allowed_types`` of ``None`` allows every
    type. ``min_amount`` of ``None`` turns the charge limit off.
    """
    allowed = (
        None if allowed_types is None else {str(name) for name in allowed_types}
    )
    minimum = None if min_amount is None else normalize_min_node_amount(min_amount)
    filtered: list[Mapping[str, Any]] = []
    for item in nodes or ():
        if not isinstance(item, Mapping):
            continue
        if allowed is not None and item.get("type") not in allowed:
            continue
        if not node_tier_allowed(item, ticked_tiers):
            continue
        if not node_enchant_allowed(item, ticked_enchants):
            continue
        if minimum is not None and node_is_skipped_by_amount(item, minimum):
            continue
        filtered.append(item)
    return filtered


def node_rank(node: Mapping[str, Any], order: Sequence[str]) -> int:
    """Return the place of the node type in ``order``.

    A type that is not in the order comes last: every such node gets the place
    after the last saved name.
    """
    node_type = node.get("type")
    if isinstance(node_type, str):
        name = node_type.strip().lower()
        for index, ordered in enumerate(order):
            if ordered == name:
                return index
    return len(order)


def zone_is_dangerous(pvp_type: object = None, zone_type: object = None) -> bool:
    """Return True for a red or restricted zone.

    Red and black PvP zones count as restricted. A corrupted or hardcore zone
    type also counts. Any other or missing value gives ``False``.
    """
    pvp = str(pvp_type or "").strip().lower()
    if pvp:
        if any(marker in pvp for marker in DANGEROUS_PVP_TYPES):
            return True
    zone = str(zone_type or "").strip().upper()
    return any(marker in zone for marker in RESTRICTED_ZONE_MARKERS)


class NodeMemory:
    """Remember recent nodes and recent danger places, with a caller clock.

    The clock is passed in on every call (``time.monotonic()`` in the GUI), so
    the tests never sleep. A missing or expired entry is ignored.
    """

    def __init__(
        self,
        *,
        cooldown_seconds: float = RECENT_NODE_COOLDOWN_SECONDS,
        danger_seconds: float = DANGER_MEMORY_SECONDS,
    ) -> None:
        self.cooldown_seconds = float(cooldown_seconds)
        self.danger_seconds = float(danger_seconds)
        self.recent_nodes: dict[Any, float] = {}
        self.danger_spots: list[tuple[float, float, float]] = []

    def prune(self, now: float) -> None:
        """Drop entries that are older than their memory time."""
        now_value = float(now)
        self.recent_nodes = {
            node_id: stamp
            for node_id, stamp in self.recent_nodes.items()
            if 0.0 <= now_value - stamp < self.cooldown_seconds
        }
        self.danger_spots = [
            spot
            for spot in self.danger_spots
            if 0.0 <= now_value - spot[2] < self.danger_seconds
        ]

    def remember_node(self, node_id: Any, now: float) -> None:
        """Remember a node that was picked or finished at ``now``."""
        if node_id is None:
            return
        self.prune(now)
        self.recent_nodes[node_id] = float(now)

    def remember_nodes(self, node_ids: Iterable[Any], now: float) -> None:
        """Remember every id in ``node_ids`` at ``now``."""
        for node_id in node_ids:
            self.remember_node(node_id, now)

    def is_recent(self, node_id: Any, now: float) -> bool:
        """Return True while ``node_id`` is inside its cooldown."""
        stamp = self.recent_nodes.get(node_id)
        if stamp is None:
            return False
        age = float(now) - stamp
        return 0.0 <= age < self.cooldown_seconds

    def recent_node_ids(self, now: float) -> set[Any]:
        """Return the ids that are still inside their cooldown at ``now``."""
        return {
            node_id for node_id in self.recent_nodes if self.is_recent(node_id, now)
        }

    def remember_danger(self, x: object, y: object, now: float) -> None:
        """Remember a place where defense started or the character died."""
        try:
            px = float(x)
            py = float(y)
        except (TypeError, ValueError):
            return
        if not (math.isfinite(px) and math.isfinite(py)):
            return
        self.prune(now)
        self.danger_spots.append((px, py, float(now)))
        if len(self.danger_spots) > DANGER_MEMORY_MAX_SPOTS:
            self.danger_spots = self.danger_spots[-DANGER_MEMORY_MAX_SPOTS:]


def pick_node(
    candidates: Iterable[Mapping[str, Any]] | None,
    order: object,
    *,
    origin: tuple[float, float] = (0.0, 0.0),
    prefer_higher_tier: bool = False,
    smart: bool = True,
    route_distances: Mapping[Any, float] | None = None,
    route_times: Mapping[Any, float] | None = None,
    mob_positions: Iterable[object] | None = None,
    zone_pvp_type: object = None,
    zone_type: object = None,
    recent_danger: Iterable[object] | None = None,
    recent_nodes: Mapping[Any, float] | None = None,
    now: float = 0.0,
) -> Mapping[str, Any] | None:
    """Return the best node from ``candidates``, or ``None`` when there is none.

    ``order`` is the saved list of node types. The first type in the list wins.
    A type that is not in the list comes last. An empty or bad ``order`` keeps
    today's rule: the nearest node of any type.

    With ``smart`` on (the default), the score inside one type uses the route
    distance and walk time from the caller, a bonus for nearby good nodes, and
    penalties for nearby mobs, a red or restricted zone, and recent danger
    places. On an equal score it prefers more charges, then a higher tier and
    enchantment. A node id in ``recent_nodes`` inside its cooldown is skipped
    when another allowed node exists.

    With ``prefer_higher_tier`` on, the highest tier of the chosen type wins
    first and the smart score decides inside one tier. The type order still
    wins over the tier, so a node of a later type never beats a node of an
    earlier type. The caller still removes the nodes that the tier ticks do not
    allow, so a tier that is not allowed is never picked.
    """
    valid_order = normalize_node_order(order)
    high_first = normalize_prefer_higher_tier(prefer_higher_tier)
    rows = [node for node in candidates or () if isinstance(node, Mapping)]
    if not rows:
        return None

    if recent_nodes:
        recent_ids = {
            node_id
            for node_id, stamp in recent_nodes.items()
            if 0.0 <= float(now) - float(stamp) < RECENT_NODE_COOLDOWN_SECONDS
        }
        if recent_ids:
            fresh = [node for node in rows if node.get("id") not in recent_ids]
            if fresh:
                rows = fresh

    mobs = _world_positions(mob_positions) if smart else []
    dangers = _danger_spots(recent_danger) if smart else []
    positions = [_node_position(node) for node in rows] if smart else []

    best: Mapping[str, Any] | None = None
    best_key: tuple[Any, ...] | None = None
    for index, node in enumerate(rows):
        rank = node_rank(node, valid_order)
        if not smart:
            distance = _distance(node, origin)
            key: tuple[Any, ...] = (
                (rank, -_tier(node), distance) if high_first else (rank, distance)
            )
        else:
            distance = _route_distance(node, origin, route_distances)
            walk_time = _route_time(node, distance, route_times)
            score = _smart_score(
                node=node,
                index=index,
                rows=rows,
                positions=positions,
                origin=origin,
                distance=distance,
                walk_time=walk_time,
                mobs=mobs,
                zone_pvp_type=zone_pvp_type,
                zone_type=zone_type,
                dangers=dangers,
                now=now,
            )
            key = (
                (rank, -_tier(node), score)
                if high_first
                else (rank, score)
            )
            key += (
                -_amount(node),
                -_tier(node),
                -_enchant(node),
                distance,
            )
        if best_key is None or key < best_key:
            best = node
            best_key = key
    return best


def _smart_score(
    *,
    node: Mapping[str, Any],
    index: int,
    rows: Sequence[Mapping[str, Any]],
    positions: Sequence[tuple[float, float] | None],
    origin: tuple[float, float],
    distance: float,
    walk_time: float,
    mobs: Sequence[tuple[float, float]],
    zone_pvp_type: object,
    zone_type: object,
    dangers: Sequence[tuple[float, float, float]],
    now: float,
) -> float:
    """Return the smart walk cost of one node. A low cost wins."""
    score = distance * ROUTE_DISTANCE_WEIGHT + walk_time * ROUTE_TIME_WEIGHT
    position = positions[index] if index < len(positions) else None
    if position is None:
        return score

    neighbors = 0
    for other_index, other_position in enumerate(positions):
        if other_index == index or other_position is None:
            continue
        if _distance_between(position, other_position) <= GROUP_RADIUS_UNITS:
            neighbors += 1
    score -= GROUP_NEIGHBOR_BONUS * min(neighbors, GROUP_MAX_NEIGHBORS)

    for mob in mobs:
        if _distance_between(position, mob) <= MOB_DANGER_RADIUS_UNITS:
            score += MOB_DANGER_PENALTY

    node_pvp = (
        node.get("pvpType")
        or node.get("pvp_type")
        or node.get("zonePvpType")
        or zone_pvp_type
    )
    node_zone_type = node.get("zoneType") or zone_type
    if zone_is_dangerous(node_pvp, node_zone_type):
        score += RED_ZONE_PENALTY

    for px, py, stamp in dangers:
        age = float(now) - float(stamp)
        if not (0.0 <= age <= DANGER_MEMORY_SECONDS):
            continue
        if _distance_between(position, (px, py)) <= DANGER_MEMORY_RADIUS_UNITS:
            score += DANGER_MEMORY_PENALTY
    return score


def _world_positions(items: Iterable[object] | None) -> list[tuple[float, float]]:
    """Return clean ``(x, y)`` world points from nodes, mobs or pairs."""
    points: list[tuple[float, float]] = []
    for item in items or ():
        point: tuple[float, float] | None = None
        if isinstance(item, Mapping):
            point = _node_position(item)
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            try:
                x = float(item[0])
                y = float(item[1])
            except (TypeError, ValueError):
                point = None
            else:
                if math.isfinite(x) and math.isfinite(y):
                    point = (x, y)
        if point is not None:
            points.append(point)
    return points


def _danger_spots(items: Iterable[object] | None) -> list[tuple[float, float, float]]:
    """Return clean ``(x, y, timestamp)`` danger spots."""
    spots: list[tuple[float, float, float]] = []
    for item in items or ():
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        try:
            x = float(item[0])
            y = float(item[1])
            stamp = float(item[2])
        except (TypeError, ValueError):
            continue
        if math.isfinite(x) and math.isfinite(y) and math.isfinite(stamp):
            spots.append((x, y, stamp))
    return spots


def _node_position(node: Mapping[str, Any]) -> tuple[float, float] | None:
    """Return the world position of a node, or ``None`` when it has none."""
    x = node.get("x")
    y = node.get("y")
    if x is None or y is None:
        return None
    try:
        px = float(x)
        py = float(y)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(px) and math.isfinite(py)):
        return None
    return (px, py)


def _route_distance(
    node: Mapping[str, Any],
    origin: tuple[float, float],
    route_distances: Mapping[Any, float] | None,
) -> float:
    """Return the route distance of a node, or its straight distance."""
    if isinstance(route_distances, Mapping):
        node_id = node.get("id")
        if node_id is not None and node_id in route_distances:
            value = route_distances[node_id]
            try:
                number = float(value)
            except (TypeError, ValueError):
                return math.inf
            return number if math.isfinite(number) else math.inf
    return _distance(node, origin)


def _route_time(
    node: Mapping[str, Any],
    distance: float,
    route_times: Mapping[Any, float] | None,
) -> float:
    """Return the walk time of a node in seconds, or the fallback estimate."""
    if isinstance(route_times, Mapping):
        node_id = node.get("id")
        if node_id is not None and node_id in route_times:
            value = route_times[node_id]
            try:
                number = float(value)
            except (TypeError, ValueError):
                return math.inf
            return number if math.isfinite(number) else math.inf
    if not math.isfinite(distance):
        return math.inf
    return max(0.0, distance) / DEFAULT_WALK_UNITS_PER_SECOND


def _distance_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Return the straight distance between two world points."""
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _amount(node: Mapping[str, Any]) -> int:
    """Return the charge count for tie-breaks, or 0 when it is missing."""
    amount = node_charge_count(node)
    return amount if amount is not None else 0


def _tier(node: Mapping[str, Any]) -> int:
    """Return the tier of a node, or 0 when it is missing or bad."""
    try:
        return int(node.get("tier"))
    except (TypeError, ValueError):
        return 0


def _enchant(node: Mapping[str, Any]) -> int:
    """Return the enchantment of a node, or 0 when it is missing or bad."""
    value = node.get("enchantment")
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _distance(node: Mapping[str, Any], origin: tuple[float, float]) -> float:
    """Return the distance from a node to ``origin``, or ``inf`` without a place."""
    position = _node_position(node)
    if position is None:
        return math.inf
    try:
        return math.hypot(position[0] - float(origin[0]), position[1] - float(origin[1]))
    except (TypeError, ValueError):
        return math.inf

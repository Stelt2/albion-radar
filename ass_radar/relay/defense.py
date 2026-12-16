"""Pure helpers for the auto defense feed and target rules.

The radar snapshot carries a ``combat`` object built by ``mobile_core`` from
the combat events: energy, real cooldowns, cast state, stun and knockdown
state, recent attackers, dead ids, the local combat flag and the harvest
cancel event. The GUI reads that object here, so the rules stay small and
testable without a Tk window or a gamepad.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

POTION_BUTTON_CHOICES = (
    "off",
    "dpad_up",
    "dpad_down",
    "a",
    "b",
    "x",
    "y",
    "left_thumb",
)
INTERRUPT_SPELL_CHOICES = ("off", "spell_1", "spell_2", "spell_3")
DEFAULT_INTERRUPT_SPELL = "spell_3"


def combat_feed(snapshot: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return the combat object of a snapshot, or an empty object."""
    if not isinstance(snapshot, Mapping):
        return {}
    combat = snapshot.get("combat")
    return dict(combat) if isinstance(combat, Mapping) else {}


def feed_in_combat(feed: Mapping[str, Any]) -> bool | None:
    """Return the InCombatStateUpdate flag, or ``None`` when unknown."""
    value = feed.get("inCombat")
    return value if isinstance(value, bool) else None


def feed_disabled(feed: Mapping[str, Any]) -> bool:
    """Return True while the local player is stunned or knocked down."""
    return bool(feed.get("stunned")) or bool(feed.get("knockedDown"))


def feed_energy(feed: Mapping[str, Any]) -> float | None:
    """Return the local energy from EnergyUpdate, or ``None``."""
    value = feed.get("energy")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def feed_spell_remaining(feed: Mapping[str, Any], slot: int) -> float | None:
    """Return the feed cooldown of a spell slot in seconds, or ``None``.

    ``None`` means the feed has no cooldown for that slot, so the local timer
    is used as before. ``0.0`` means the feed says the spell is ready.
    """
    cooldowns = feed.get("cooldowns")
    if not isinstance(cooldowns, Mapping):
        return None
    value = cooldowns.get(str(slot))
    if value is None:
        value = cooldowns.get(slot)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(0.0, float(value) / 1000.0)


def feed_attackers(feed: Mapping[str, Any]) -> list[int]:
    """Return the ids that hit the local player recently."""
    raw = feed.get("attackers")
    if not isinstance(raw, list):
        return []
    return [value for value in raw if isinstance(value, int) and not isinstance(value, bool)]


def feed_has_attacker_ages(feed: Mapping[str, Any]) -> bool:
    """Return True when the feed carries the age of each attacker's hit."""
    return isinstance(feed.get("attackerAgesMs"), Mapping)


def feed_attacker_ages(feed: Mapping[str, Any]) -> dict[int, float]:
    """Return the age in seconds of each attacker's last hit.

    An empty dict means the feed has no hit ages, so the caller must fall
    back to the older list of attacker ids.
    """
    raw = feed.get("attackerAgesMs")
    if not isinstance(raw, Mapping):
        return {}
    ages: dict[int, float] = {}
    for key, value in raw.items():
        try:
            attacker_id = int(key)
        except (TypeError, ValueError):
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if math.isfinite(number) and number >= 0.0:
            ages[attacker_id] = number / 1000.0
    return ages


def feed_last_attacker(feed: Mapping[str, Any]) -> int | None:
    """Return the id of the last attacker, or ``None``."""
    value = feed.get("lastAttackerId")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def feed_dead_ids(feed: Mapping[str, Any]) -> set[int]:
    """Return the ids that died recently."""
    raw = feed.get("deadIds")
    if not isinstance(raw, list):
        return set()
    return {value for value in raw if isinstance(value, int) and not isinstance(value, bool)}


def feed_casting(feed: Mapping[str, Any]) -> bool:
    """Return True while the feed reports a cast in progress."""
    return bool(feed.get("casting"))


def feed_enemy_cast(feed: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the active enemy cast when it is dangerous, or ``None``."""
    cast = feed.get("enemyCast")
    if not isinstance(cast, Mapping):
        return None
    if not bool(cast.get("dangerous")):
        return None
    return dict(cast)


def feed_harvest_cancel_ms(feed: Mapping[str, Any]) -> int | None:
    """Return the timestamp of the last HarvestCancel event, or ``None``."""
    value = feed.get("harvestCancelledAtMs")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def hostile_targets(snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return every live mob and player except the local player, with distance."""
    local_player = snapshot.get("localPlayer") or {}
    own_id = local_player.get("id")
    try:
        lx = float(local_player.get("x"))
        ly = float(local_player.get("y"))
    except (TypeError, ValueError):
        return []
    targets: list[dict[str, Any]] = []
    for kind, bucket in (("mob", "mobs"), ("player", "players")):
        for marker in snapshot.get(bucket) or []:
            if not isinstance(marker, Mapping):
                continue
            marker_id = marker.get("id")
            if marker_id is None or marker_id == own_id:
                continue
            health = marker.get("health")
            if (
                isinstance(health, (int, float))
                and not isinstance(health, bool)
                and float(health) <= 0.0
            ):
                continue
            try:
                x = float(marker.get("x"))
                y = float(marker.get("y"))
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            distance = math.hypot(x - lx, y - ly)
            entry = dict(marker)
            entry["kind"] = kind
            entry["distance"] = distance
            targets.append(entry)
    return targets


def retreat_directions(
    snapshot: Mapping[str, Any], threats: list[dict[str, Any]]
) -> list[str]:
    """Return the stick directions away from the average threat position."""
    local_player = snapshot.get("localPlayer") or {}
    try:
        lx = float(local_player.get("x"))
        ly = float(local_player.get("y"))
    except (TypeError, ValueError):
        return []
    if not threats:
        return []
    try:
        ax = sum(float(item.get("x")) for item in threats) / len(threats)
        ay = sum(float(item.get("y")) for item in threats) / len(threats)
    except (TypeError, ValueError):
        return []
    dx = lx - ax
    dy = ly - ay
    dirs: list[str] = []
    if abs(dx) > 0.05:
        dirs.append("right" if dx > 0.0 else "left")
    if abs(dy) > 0.05:
        dirs.append("down" if dy > 0.0 else "up")
    if not dirs:
        dirs.append("left")
    return dirs


def retreat_direction_candidates(
    snapshot: Mapping[str, Any], threats: list[dict[str, Any]]
) -> list[tuple[str, ...]]:
    """Return the eight retreat directions, most away from the threats first.

    Each entry is a stick direction tuple in the same form as
    :func:`retreat_directions`. The list is ordered by the dot product with the
    away vector, so the direct away direction comes first and the walkable
    fallback comes after it when the caller checks the no-walk grid.
    """
    local_player = snapshot.get("localPlayer") or {}
    try:
        lx = float(local_player.get("x"))
        ly = float(local_player.get("y"))
    except (TypeError, ValueError):
        return []
    if not threats:
        return []
    try:
        ax = sum(float(item.get("x")) for item in threats) / len(threats)
        ay = sum(float(item.get("y")) for item in threats) / len(threats)
    except (TypeError, ValueError):
        return []
    dx = lx - ax
    dy = ly - ay
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length <= 1e-6:
        dx, dy = -1.0, 0.0
    else:
        dx /= length
        dy /= length
    vectors = (
        (1, 0),
        (-1, 0),
        (0, 1),
        (0, -1),
        (1, 1),
        (1, -1),
        (-1, 1),
        (-1, -1),
    )
    scored: list[tuple[float, int, tuple[str, ...]]] = []
    for index, (vx, vy) in enumerate(vectors):
        norm = math.hypot(vx, vy)
        score = (vx * dx + vy * dy) / norm
        dirs: list[str] = []
        if vx > 0:
            dirs.append("right")
        elif vx < 0:
            dirs.append("left")
        if vy > 0:
            dirs.append("down")
        elif vy < 0:
            dirs.append("up")
        scored.append((score, index, tuple(dirs)))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [dirs for _, _, dirs in scored]


def normalize_potion_button(value: Any) -> str:
    """Return a saved potion button, or ``off`` for a bad value."""
    if isinstance(value, str) and value in POTION_BUTTON_CHOICES:
        return value
    return "off"


def normalize_interrupt_spell(value: Any) -> str:
    """Return a saved interrupt spell, or the default for a bad value."""
    if isinstance(value, str) and value in INTERRUPT_SPELL_CHOICES:
        return value
    if value is None:
        return DEFAULT_INTERRUPT_SPELL
    return "off"


def clamp_retreat_percent(value: Any, fallback: int) -> int:
    """Return the retreat health percent as a whole number from 5 to 90."""
    if isinstance(value, bool):
        return fallback
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(number):
        return fallback
    return max(5, min(90, int(round(number))))

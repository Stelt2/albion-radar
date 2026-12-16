"""Cooldown-aware combat casting support.

The radar snapshots carry no ability cooldown data, so the caster keeps a local
timer for each ability. It presses a button, holds it for a short moment, and
blocks that button until the timer expires.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CastSpec:
    """One combat ability and the pad input that fires it."""

    name: str
    button: str
    cooldown: float
    cast_time: float = 0.0
    enabled: bool = True
    modifier: str | None = None
    #: Press the button a second time, for spells that ask for a confirmation.
    confirm: bool = False


# Albion controller defaults: X, Y and B are main-hand spell slots one to three.
# Edit the cooldowns to match your weapon. Each cooldown is the wait after the
# cast ends, so a too short value only makes the game ignore an early press.
# ``cast_time`` is the wait until the next cast, so a long cast is not cut
# off by another button. ``0.0`` means the next spell can start at once. The
# pad holds each button for a short fixed time and sends no stick input while
# it is held.
DEFAULT_ROTATION: tuple[CastSpec, ...] = (
    CastSpec("spell_1", "x", cooldown=8.0, cast_time=0.0),
    CastSpec("spell_2", "y", cooldown=12.0, cast_time=0.0),
    CastSpec("spell_3", "b", cooldown=15.0, cast_time=0.0),
)


class CooldownTracker:
    """Store the next ready time of each ability."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._ready_at: dict[str, float] = {}

    def _now(self, now: float | None) -> float:
        return self._clock() if now is None else float(now)

    def is_ready(self, name: str, now: float | None = None) -> bool:
        """Return ``True`` when the ability has no wait left."""
        return self._now(now) >= self._ready_at.get(name, 0.0)

    def remaining(self, name: str, now: float | None = None) -> float:
        """Return the seconds left before the ability is ready."""
        return max(0.0, self._ready_at.get(name, 0.0) - self._now(now))

    def mark_cast(
        self, spec: CastSpec, now: float | None = None, *, hold: float = 0.0
    ) -> None:
        """Start the cooldown of ``spec`` after the hold time."""
        moment = self._now(now)
        self._ready_at[spec.name] = (
            moment + max(0.0, float(hold)) + max(0.0, float(spec.cooldown))
        )

    def penalize(
        self, name: str, seconds: float, now: float | None = None
    ) -> None:
        """Push the ready time out after a failed cast."""
        moment = self._now(now)
        self._ready_at[name] = max(
            self._ready_at.get(name, moment), moment + max(0.0, float(seconds))
        )

    def reset(self) -> None:
        """Clear every cooldown."""
        self._ready_at.clear()

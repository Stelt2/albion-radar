"""Lightweight event-path telemetry used by :class:`ass_radar.events.RadarEventBus`."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from threading import RLock
from typing import Callable

from ass_radar.events import RadarEvent, RuntimeSource


@dataclass(frozen=True)
class EventPathSnapshot:
    """Point-in-time summary of published radar events by runtime source."""

    revision: int
    total_published: int
    counts_by_source: dict[str, int] = field(default_factory=dict)
    last_published_ms: int | None = None
    last_reset_source: str | None = None
    last_reset_ms: int | None = None


class EventPathStats:
    """Thread-safe tracker for radar event publication counts and source resets."""

    def __init__(self, *, clock_ms: Callable[[], int] | None = None) -> None:
        self._clock_ms = clock_ms if clock_ms is not None else lambda: int(time.time() * 1000)
        self._lock = RLock()
        self._revision = 0
        self._total_published = 0
        self._counts_by_source: dict[str, int] = {}
        self._last_published_ms: int | None = None
        self._last_reset_source: str | None = None
        self._last_reset_ms: int | None = None

    def record_published(self, event: RadarEvent) -> None:
        """Record one published event under its normalized runtime source."""
        source = RuntimeSource.normalize(event.runtime_source).value
        now_ms = int(self._clock_ms())
        with self._lock:
            self._total_published += 1
            self._counts_by_source[source] = self._counts_by_source.get(source, 0) + 1
            self._last_published_ms = now_ms

    def reset_source(self, source: RuntimeSource | str) -> int:
        """Reset counters for one runtime source and return the updated revision."""
        normalized = RuntimeSource.normalize(source).value
        now_ms = int(self._clock_ms())
        with self._lock:
            self._counts_by_source[normalized] = 0
            self._revision += 1
            self._last_reset_source = normalized
            self._last_reset_ms = now_ms
            return self._revision

    def snapshot(self) -> EventPathSnapshot:
        """Return an immutable snapshot of current event-path statistics."""
        with self._lock:
            return EventPathSnapshot(
                revision=self._revision,
                total_published=self._total_published,
                counts_by_source=dict(self._counts_by_source),
                last_published_ms=self._last_published_ms,
                last_reset_source=self._last_reset_source,
                last_reset_ms=self._last_reset_ms,
            )

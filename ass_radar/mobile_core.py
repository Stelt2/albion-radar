"""Platform-neutral, bounded marker state for the Phone Radar bridge."""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from ass_radar.events import RadarEvent
from ass_radar.player_positions import is_plausible_player_position, is_trusted_player_position_source, is_trusted_player_spawn_position_source
from ass_radar.relay.processor import RelayPhotonProcessor

_MAX_ENTITIES = 512
_MAX_TEXT_LENGTH = 128
_MAX_ENTITY_ID = 9007199254740991
_MAX_ABSOLUTE_POSITION = 100000
# The game sends a move event only when an entity moves, so a player or a mob
# that stands still next to you goes quiet. Keep a quiet marker that is near
# you, and drop a quiet marker that is far away, where its position is stale.
_PLAYER_MOB_NEAR_TTL_MS = 300000
_PLAYER_MOB_FAR_TTL_MS = 5000
_PLAYER_MOB_NEAR_DISTANCE = 80.0
_OBJECT_TTL_MS = 40000
_RESOURCE_TTL_MS = 180000
_EQUIPMENT_RESPONSE_TTL_MS = 5000
_UNDER_ATTACK_TTL_MS = 3000
# Combat feed: who hit the local player, who died, real cooldowns, energy,
# casts, stun and knockdown state. Each value has a short lifetime, so a lost
# end event cannot pin the bot in combat or in a disabled state.
_ATTACKER_TTL_MS = 3000
_DEATH_TTL_MS = 15000
_IN_COMBAT_TTL_MS = 60000
_CAST_TTL_MS = 6000
_HARVEST_CANCEL_TTL_MS = 5000
_STUN_DEFAULT_MS = 2500
_KNOCKDOWN_DEFAULT_MS = 3000
_MAX_ENERGY_VALUE = 1000000.0
_MAX_COOLDOWN_SECONDS = 3600.0
_DAMAGE_EVENT_CODES = frozenset({6, 7})
_HEALTH_EVENT_CODES = frozenset({6, 7, 91})
_BUCKET_NAMES = ('players', 'resources', 'mobs', 'chests', 'objects')
_MAX_BUFFER_LENGTH = 512
_MAX_MOBILE_FLOWS = 512
_MAX_MOBILE_PAYLOAD_BYTES = 65536
_MOBILE_FLOW_DIRECTIONS = frozenset({'client_to_upstream', 'upstream_to_client'})
_MAX_MOBILE_CATALOG_BYTES = 524288
_MAX_MOBILE_CATALOG_MAPS = 1024
_MAX_MOBILE_MOB_AVATARS = 16384
_MAX_MOBILE_ITEM_ICONS = 65536
_MAX_EQUIPMENT_ICON_SLOTS = 9
_MAX_INVENTORY_ITEMS = 64
_MAX_INVENTORY_SLOTS = 512
_ITEM_BASELINE_MS = 2000
_MAX_PENDING_ITEMS = 256
_MAX_ITEM_ID = 1000000
_MAX_ITEM_AMOUNT = 1000000
_MAX_CLEANUP_INTERVAL_MS = 60000
_FALLBACK_ZONE_BOUNDS = {'minX': -412.5, 'minY': -412.5, 'maxX': 412.5, 'maxY': 412.5}
_MOBILE_CATALOG_ASSET = re.compile(r'^maps/[A-Za-z0-9#-]+\.webp$')
_MOBILE_CATALOG_IMAGE_STEM = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_@-]{0,127}$')
_MOBILE_RESOURCE_TYPES = ((0, 5, 'log'), (6, 10, 'rock'), (11, 15, 'fiber'), (16, 22, 'hide'), (23, 27, 'ore'))
_MOBILE_RESOURCE_FAMILIES = ('fiber', 'hide', 'log', 'ore', 'rock')
_MOBILE_MARKER_STYLES = {
    'caged': 'cage',
    'chest:blue': 'blue',
    'chest:green': 'green',
    'chest:legendary': 'legendary',
    'chest:rare': 'rare',
    'fishing': 'fish',
    'localPlayer': 'local-player-glyph',
    'mob': 'mob-glyph',
    'player': 'player-glyph',
}
# The market watch is a debug aid. It keeps a short record of the events that
# could carry market data, so the relay can tell whether live prices arrive in
# clear text or encrypted. The newest line is last and the buffer is bounded.
_MARKET_WATCH_MAX_LINES = 500
_MARKET_WATCH_MANY_PARAMETERS = 8
_MARKET_WATCH_LONG_PAYLOAD_BYTES = 32
_MARKET_WATCH_MAX_LINE_LENGTH = 160
_MARKET_WATCH_MAX_TEXT = 40
# The full dump goes to its own file, so the short run log stays readable.
_MARKET_DUMP_MAX_BYTES = 20 * 1024 * 1024
_MARKET_DUMP_MAX_LINE = 4000
_MARKET_DUMP_MAX_LIST = 40
_MARKET_DUMP_MAX_HEX = 120
_MARKET_DUMP_MAX_SAMPLE = 200
_MARKET_WATCH_KNOWN_EVENT_CODES = frozenset({
    1, 2, 3, 6, 7, 22, 26, 27, 29, 30, 32, 39, 40, 41, 46, 47, 90, 91,
    123, 143, 211, 358, 361, 393, 532, 533,
})
_MARKET_WATCH_KEY_WORDS = (
    'amount', 'buy', 'count', 'item', 'offer', 'price', 'quantity', 'sell', 'stack',
)
_MARKET_WATCH_LABEL_CHARS = frozenset(
    'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-.'
)


class MarketWatch:
    """Bounded in-memory record of the events that could carry market data."""

    def __init__(
        self,
        *,
        limit: int = _MARKET_WATCH_MAX_LINES,
        log: Callable[[str], None] | None = None,
        log_codes: Callable[[str], None] | None = None,
        dump_path: Path | None = None,
        dump_limit: int = _MARKET_DUMP_MAX_BYTES,
        feed: Any = None,
    ) -> None:
        self._limit = max(1, int(limit))
        self._lines: deque[str] = deque(maxlen=self._limit)
        self._codes: dict[int, dict[str, Any]] = {}
        self._packets = 0
        self._lock = threading.RLock()
        self._enabled = False
        self._log = _append_market_watch_log if log is None else log
        self._log_codes = _append_market_codes_log if log_codes is None else log_codes
        self._dump_path = dump_path if dump_path is not None else _market_dump_path()
        self._dump_limit = max(1, int(dump_limit))
        self._dump_file: Any = None
        self._dump_bytes = 0
        self._dump_stopped = False
        self._auction_keys_logged = False
        self.feed = feed

    @property
    def enabled(self) -> bool:
        """Say whether the watch records new events."""
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Turn the watch on or off, and open or close the dump file."""
        enabled = bool(enabled)
        with self._lock:
            if enabled == self._enabled:
                return
            self._enabled = enabled
            if enabled:
                self._open_dump_locked()
            else:
                self._close_dump_locked()

    @property
    def dump_path(self) -> Path:
        """Return the path of the full dump file."""
        return self._dump_path

    @property
    def dump_open(self) -> bool:
        """Say whether the dump file is open."""
        with self._lock:
            return self._dump_file is not None

    @property
    def dump_stopped(self) -> bool:
        """Say whether the dump stopped at its size cap."""
        with self._lock:
            return self._dump_stopped

    def _open_dump_locked(self) -> None:
        """Open the dump file once, in append mode."""
        self._dump_stopped = False
        self._dump_bytes = 0
        try:
            self._dump_path.parent.mkdir(parents=True, exist_ok=True)
            if self._dump_path.is_file():
                self._dump_bytes = self._dump_path.stat().st_size
            if self._dump_bytes >= self._dump_limit:
                self._dump_stopped = True
                self._lines.append('dump stopped at 20 MB')
                return
            self._dump_file = self._dump_path.open('a', encoding='utf-8')
        except OSError:
            self._dump_file = None

    def _close_dump_locked(self) -> None:
        """Close the dump file when the watch turns off."""
        handle = self._dump_file
        self._dump_file = None
        if handle is None:
            return
        try:
            handle.close()
        except OSError:
            return

    def _write_dump_locked(self, line: str) -> None:
        """Append one dump line, flush it, and stop at the size cap."""
        handle = self._dump_file
        if handle is None or self._dump_stopped:
            return
        data = line + '\n'
        size = len(data.encode('utf-8', 'replace'))
        if self._dump_bytes + size > self._dump_limit:
            self._dump_stopped = True
            self._close_dump_locked()
            self._lines.append('dump stopped at 20 MB')
            return
        try:
            handle.write(data)
            handle.flush()
            self._dump_bytes += size
        except OSError:
            self._dump_stopped = True
            self._close_dump_locked()

    def save_dump(self, path: Path | None = None) -> Path | None:
        """Write the detail lines to a timestamped file and return its path."""
        target = path if path is not None else _market_save_path()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('w', encoding='utf-8') as handle:
                for line in self.lines():
                    handle.write(line + '\n')
        except OSError:
            return None
        return target

    def clear(self) -> None:
        """Drop every line and code count, and log the summary once."""
        with self._lock:
            summary = ' | '.join(self._summary_lines_locked())[:2000]
            self._lines.clear()
            self._codes.clear()
            self._packets = 0
        try:
            self._log_codes(summary)
        except Exception:
            return None

    def lines(self) -> list[str]:
        """Return the recorded lines, oldest first."""
        with self._lock:
            return list(self._lines)

    def code_lines(self) -> list[str]:
        """Return one fixed-width line per code, sorted by code."""
        with self._lock:
            return [
                _market_code_line(code, self._codes[code])
                for code in sorted(self._codes)
            ]

    def summary_lines(self) -> list[str]:
        """Return the packet count and one fixed-width line per code."""
        with self._lock:
            return self._summary_lines_locked()

    def _summary_lines_locked(self) -> list[str]:
        header = f'packets {self._packets}  codes {len(self._codes)}'
        return [header] + [
            _market_code_line(code, self._codes[code]) for code in sorted(self._codes)
        ]

    def packet_count(self) -> int:
        """Return how many packets the relay passed while the watch was on."""
        with self._lock:
            return self._packets

    def note_packet(self) -> None:
        """Count one packet the relay passed, while the watch is on."""
        with self._lock:
            if self._enabled:
                self._packets += 1

    def observe(
        self,
        kind: object,
        code: object,
        parameters: object,
        *,
        zone: str | None = None,
    ) -> str | None:
        """Record one event when the watch is on, and return the new line."""
        with self._lock:
            if not self._enabled:
                return None
        if type(code) is not int or not 0 <= code <= 65535:
            return None
        normalized = _normalize_parameters(parameters)
        count = len(normalized) if normalized is not None else 0
        with self._lock:
            dumping = self._dump_file is not None and not self._dump_stopped
            entry = self._codes.get(code)
            new_code = entry is None
            dump_line = _market_dump_line(kind, code, parameters) if dumping else ''
            if entry is None:
                entry = {
                    'count': 0,
                    'min': count,
                    'max': count,
                    'hex': _market_hex(parameters),
                }
                self._codes[code] = entry
                if dumping:
                    keys = _market_key_list(parameters)
                    sample = dump_line[:_MARKET_DUMP_MAX_SAMPLE]
                    self._write_dump_locked(
                        f'code {code} first seen, params {keys}, sample {sample}'
                    )
            entry['count'] += 1
            entry['min'] = min(entry['min'], count)
            entry['max'] = max(entry['max'], count)
            code_line = _market_code_line(code, entry)
            if dumping:
                self._write_dump_locked(dump_line)
                if not self._auction_keys_logged:
                    auction = _market_auction_object(parameters)
                    if auction is not None:
                        self._auction_keys_logged = True
                        keys = ', '.join(str(key) for key in auction.keys())
                        body = json.dumps(auction, ensure_ascii=False, default=str)
                        self._write_dump_locked(
                            f'auction keys: {keys} | auction object: {body}'[
                                :_MARKET_DUMP_MAX_LINE
                            ]
                        )
        if self.feed is not None:
            try:
                self.feed.ingest(kind, code, parameters, zone=zone)
            except Exception:
                pass
        if new_code:
            try:
                self._log_codes(code_line)
            except Exception:
                pass
        try:
            line = _market_watch_line(code, parameters)
        except Exception:
            return None
        if line is None:
            return None
        with self._lock:
            self._lines.append(line)
        try:
            self._log(line)
        except Exception:
            return None
        return line


def _append_market_watch_log(line: str) -> None:
    """Write one market line to ``~/.ass_radar/logs/run.log``."""
    try:
        from ass_radar.relay.run_log import append_log

        append_log('market', line)
    except Exception:
        return None


def _append_market_codes_log(line: str) -> None:
    """Write one code summary line to ``~/.ass_radar/logs/run.log``."""
    try:
        from ass_radar.relay.run_log import append_log

        append_log('market codes', line)
    except Exception:
        return None


def _market_code_line(code: int, entry: Mapping[str, Any]) -> str:
    """Return one fixed-width summary line for an event code."""
    count = int(entry.get('count', 0))
    low = int(entry.get('min', 0))
    high = int(entry.get('max', 0))
    params = f'{low}' if low == high else f'{low}-{high}'
    first = entry.get('hex')
    hex_text = first if isinstance(first, str) and first else '-'
    return f'{code:>5}  count {count:<6}  params {params:<5}  first {hex_text}'


def _market_hex(parameters: object) -> str:
    """Return the first 60 payload bytes as hex, or ``-`` when there are none."""
    try:
        raw = _market_first_bytes(parameters)
    except Exception:
        return '-'
    if not raw:
        return '-'
    return ' '.join(f'{byte:02x}' for byte in raw[:60])


def _market_first_bytes(parameters: object) -> bytes:
    """Return the first byte buffer inside one event payload."""
    if isinstance(parameters, Mapping):
        values = list(parameters.values())
    elif isinstance(parameters, (list, tuple)):
        values = list(parameters)
    else:
        return b''
    for value in values:
        raw = _market_bytes(value)
        if raw:
            return raw
        if isinstance(value, (list, tuple)):
            for item in value:
                raw = _market_bytes(item)
                if raw:
                    return raw
        elif isinstance(value, dict):
            for item in value.values():
                raw = _market_bytes(item)
                if raw:
                    return raw
    return b''


def _market_bytes(value: object) -> bytes:
    """Return the bytes of one buffer value, or empty bytes."""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, dict) and value.get('type') == 'Buffer':
        data = value.get('data')
        if isinstance(data, list):
            try:
                return bytes(
                    int(item) & 255
                    for item in data
                    if isinstance(item, int) and not isinstance(item, bool)
                )
            except (TypeError, ValueError):
                return b''
    return b''


def _market_log_dir() -> Path:
    """Return the log folder, without a hard dependency on the relay."""
    try:
        from ass_radar.relay.run_log import LOG_DIR

        return LOG_DIR
    except Exception:
        return Path.home() / '.ass_radar' / 'logs'


def _market_dump_path() -> Path:
    """Return the path of the full market dump file."""
    return _market_log_dir() / 'market-dump.log'


def _market_save_path() -> Path:
    """Return a timestamped path for a saved copy of the detail lines."""
    stamp = time.strftime('%Y%m%d-%H%M%S')
    return _market_log_dir() / f'market-dump-{stamp}.log'


def _market_dump_line(kind: object, code: int, parameters: object) -> str:
    """Return one full dump line, or ``bad`` when the payload is odd."""
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    kind_text = kind if isinstance(kind, str) and kind else 'unknown'
    try:
        normalized = _normalize_parameters(parameters)
        if normalized is None:
            return f'{stamp} | code {code} | {kind_text} | bad'
        size = _market_message_bytes(normalized)
        parts = [f'{stamp} | code {code} | {kind_text} | {size} bytes']
        for key in sorted(normalized, key=lambda item: str(item)):
            parts.append(f'{key}={_market_dump_value(normalized[key])}')
        return ' '.join(parts)[:_MARKET_DUMP_MAX_LINE]
    except Exception:
        return f'{stamp} | code {code} | {kind_text} | bad'


def _market_dump_value(value: object) -> str:
    """Return one parameter value as text for the dump."""
    if isinstance(value, (bytes, bytearray)):
        return _market_hex_bytes(value, _MARKET_DUMP_MAX_HEX)
    if isinstance(value, dict) and value.get('type') == 'Buffer':
        return _market_hex_bytes(_market_bytes(value), _MARKET_DUMP_MAX_HEX)
    if isinstance(value, list):
        head = ', '.join(
            _market_dump_scalar(item) for item in value[:_MARKET_DUMP_MAX_LIST]
        )
        return f'[{len(value)}] {head}'
    return _market_dump_scalar(value)


def _market_dump_scalar(value: object, depth: int = 0) -> str:
    """Return one small value as text, without deep recursion."""
    if isinstance(value, (bytes, bytearray)):
        return _market_hex_bytes(value, 24)
    if isinstance(value, dict) and value.get('type') == 'Buffer':
        return _market_hex_bytes(_market_bytes(value), 24)
    if isinstance(value, list):
        return f'[{len(value)}]'
    if isinstance(value, dict):
        if depth >= 1:
            return f'{{{len(value)}}}'
        items = list(value.items())[:20]
        body = ', '.join(
            f'{key}={_market_dump_scalar(item, depth + 1)}' for key, item in items
        )
        return f'{{{len(value)}}} {body}'
    if isinstance(value, str):
        text = (
            value.replace('\\', '\\\\')
            .replace('"', '\\"')
            .replace('\n', ' ')
            .replace('\r', ' ')
        )
        return f'"{text[:200]}"'
    if value is None:
        return 'None'
    if isinstance(value, bool):
        return 'True' if value else 'False'
    if isinstance(value, (int, float)):
        return str(value)[:40]
    return f'<{type(value).__name__}>'


def _market_hex_bytes(raw: bytes, limit: int) -> str:
    """Return the first bytes as hex, or ``-`` when there are none."""
    if not raw:
        return '-'
    return ' '.join(f'{byte:02x}' for byte in raw[:limit])


def _market_message_bytes(parameters: Mapping[int, Any]) -> int:
    """Return a rough byte size of one message payload."""
    total = 0
    for key, value in parameters.items():
        total += len(str(key)) + 1 + _market_value_size(value)
    return total


def _market_value_size(value: object) -> int:
    """Return a rough byte size of one parameter value."""
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if isinstance(value, dict) and value.get('type') == 'Buffer':
        return _market_buffer_length(value)
    if isinstance(value, str):
        return len(value.encode('utf-8', 'replace'))
    if isinstance(value, bool):
        return 1
    if isinstance(value, (int, float)):
        return 8
    if isinstance(value, list):
        return 4 + sum(_market_value_size(item) for item in value[:1000])
    if isinstance(value, dict):
        total = 4
        for key, item in list(value.items())[:1000]:
            total += len(str(key)) + 1 + _market_value_size(item)
        return total
    return 0


def _market_auction_object(parameters: object) -> dict[str, Any] | None:
    """Return the first auction object in one message, or ``None``."""
    try:
        from ass_radar.relay.market_feed import first_auction_object

        return first_auction_object(parameters)
    except Exception:
        return None


def _market_key_list(parameters: object) -> str:
    """Return the parameter keys of one event as text."""
    try:
        normalized = _normalize_parameters(parameters)
    except Exception:
        return '-'
    if not normalized:
        return '-'
    keys = sorted(normalized, key=lambda item: str(item))
    return ','.join(str(key) for key in keys)[:200]


def _market_watch_line(code: int, parameters: object) -> str | None:
    """Return the watch line for one event, or ``None`` when it is not market-shaped."""
    normalized = _normalize_parameters(parameters)
    if normalized is None:
        return None
    binary = _market_binary_bytes(normalized)
    count = len(normalized)
    size = f'{binary} bytes' if binary else f'{count} params'
    readable = _market_readable_part(normalized)
    if readable is not None:
        return f'code {code}, {size}, readable: {readable}'[:_MARKET_WATCH_MAX_LINE_LENGTH]
    if code not in _MARKET_WATCH_KNOWN_EVENT_CODES and (
        count >= _MARKET_WATCH_MANY_PARAMETERS or binary >= _MARKET_WATCH_LONG_PAYLOAD_BYTES
    ):
        return f'code {code}, {size}, unreadable'
    return None


def _market_binary_bytes(parameters: Mapping[int, Any]) -> int:
    """Return the binary byte count of one event payload."""
    total = 0
    for value in parameters.values():
        total += _market_value_bytes(value)
    return total


def _market_value_bytes(value: object) -> int:
    """Return the binary byte count inside one parameter value."""
    direct = _market_buffer_length(value)
    if direct:
        return direct
    if isinstance(value, list):
        return sum(_market_buffer_length(item) for item in value)
    if isinstance(value, dict):
        return sum(_market_buffer_length(item) for item in value.values())
    return 0


def _market_buffer_length(value: object) -> int:
    """Return the length of a byte buffer, or 0 for any other value."""
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if isinstance(value, dict) and value.get('type') == 'Buffer':
        data = value.get('data')
        if isinstance(data, list):
            return len(data)
    return 0


def _market_readable_part(parameters: Mapping[int, Any]) -> str | None:
    """Return the readable part of a market-shaped event, or ``None``."""
    items = _market_item_list(parameters)
    if items is not None:
        return items
    offer = _market_offer_dict(parameters)
    if offer is not None:
        return offer
    columns = _market_number_columns(parameters)
    labels = _market_labels(parameters)
    if columns and labels:
        return f'{labels[0]}, {len(columns)} number columns x {len(columns[0])}'
    if len(columns) >= 2:
        return f'{len(columns)} number columns x {len(columns[0])}'
    return None


def _market_item_list(parameters: Mapping[int, Any]) -> str | None:
    """Describe a list of item or offer entries that carry numbers."""
    for value in parameters.values():
        if not isinstance(value, list) or not value:
            continue
        entries = [item for item in value if isinstance(item, dict)]
        if not entries:
            continue
        if not any(_market_number_fields(item) >= 2 for item in entries):
            continue
        keys = sorted({str(key) for key in entries[0]})[:6]
        joined = ', '.join(keys)
        suffix = f' ({joined})' if joined else ''
        return f'list of {len(value)} entries{suffix}'
    return None


def _market_offer_dict(parameters: Mapping[int, Any]) -> str | None:
    """Describe a nested offer with a price or quantity field."""
    for value in parameters.values():
        if not isinstance(value, dict):
            continue
        for key, item in value.items():
            if not isinstance(key, str):
                continue
            if not any(word in key.lower() for word in _MARKET_WATCH_KEY_WORDS):
                continue
            numbers = [entry for entry in item] if isinstance(item, list) else [item]
            if any(_market_is_number(entry) for entry in numbers):
                return f'{key}={_market_brief(item)}'
    return None


def _market_number_columns(parameters: Mapping[int, Any]) -> list[list[Any]]:
    """Return the integer or float columns of one event."""
    columns: list[list[Any]] = []
    for value in parameters.values():
        if not isinstance(value, list) or len(value) < 3:
            continue
        if all(_market_is_number(item) for item in value):
            columns.append(value)
    return columns


def _market_labels(parameters: Mapping[int, Any]) -> list[str]:
    """Return the item-like text values of one event."""
    labels: list[str] = []
    for value in parameters.values():
        if not isinstance(value, str):
            continue
        text = value.strip()
        if not 2 <= len(text) <= _MARKET_WATCH_MAX_TEXT:
            continue
        if not any(char.isalpha() for char in text):
            continue
        if any(char not in _MARKET_WATCH_LABEL_CHARS for char in text):
            continue
        labels.append(text)
    return labels


def _market_number_fields(value: Mapping[Any, Any]) -> int:
    """Return how many numeric fields a mapping holds."""
    return sum(1 for item in value.values() if _market_is_number(item))


def _market_is_number(value: object) -> bool:
    """Say whether a value is a finite integer or float."""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _market_brief(value: object) -> str:
    """Return a short, safe text of one small value."""
    if _market_is_number(value):
        return str(value)[:20]
    if isinstance(value, str):
        return value[:_MARKET_WATCH_MAX_TEXT]
    if isinstance(value, list):
        parts = []
        for item in value[:3]:
            if _market_is_number(item) or isinstance(item, str):
                parts.append(_market_brief(item))
        joined = ', '.join(parts)
        return f'[{joined}]'
    return type(value).__name__


# The one watch the relay records into and the window reads.
MARKET_WATCH = MarketWatch()
try:
    from ass_radar.relay.market_feed import MARKET_FEED

    MARKET_WATCH.feed = MARKET_FEED
except Exception:
    pass


@dataclass(frozen=True, slots=True)
class MobileCatalog:
    """Validated, bounded lookup data staged with the Android package."""
    maps: dict[str, dict[str, Any]]
    resource_types: tuple[tuple[int, int, str], ...]
    mob_avatars: tuple[str | None, ...]
    item_icons: tuple[str | None, ...]


@dataclass(slots=True)
class MobileRadarState:
    """Python-owned state whose snapshot is the sole mobile UI boundary."""
    clock_ms: Callable[[], int] = field(default_factory=lambda: int(time.time() * 1000))
    revision: int = 0
    zone_session_id: int = 0
    map_id: str | None = None
    zone_name: str = ""
    map_asset: str | None = None
    bounds: dict[str, float] = field(default_factory=lambda: {'minX': 0.0, 'minY': 0.0, 'maxX': 1.0, 'maxY': 1.0})
    local_player_id: int | None = None
    local_player: dict[str, Any] = field(default_factory=lambda: {'x': 0.0, 'y': 0.0})
    players: dict[int, dict[str, Any]] = field(default_factory=dict)
    resources: dict[int, dict[str, Any]] = field(default_factory=dict)
    mobs: dict[int, dict[str, Any]] = field(default_factory=dict)
    chests: dict[int, dict[str, Any]] = field(default_factory=dict)
    objects: dict[int, dict[str, Any]] = field(default_factory=dict)
    inventory: dict[int, dict[str, Any]] = field(default_factory=dict)
    # Combat feed state filled by the router from the combat events.
    combat: dict[str, Any] = field(default_factory=dict)

    def snapshot(self) -> dict[str, Any]:
        """Return independent JSON-safe marker data without packet-derived internals."""
        captured_at_ms = _safe_clock_value(self.clock_ms) or 0
        local_player = dict(self.local_player)
        if not isinstance(local_player.get('mounted'), bool):
            tracked_player = self.players.get(local_player.get('id'))
            if tracked_player is not None and isinstance(tracked_player.get('mounted'), bool):
                local_player['mounted'] = tracked_player['mounted']
        last_damaged_ms = _safe_timestamp(local_player.get('lastDamagedMs'))
        if last_damaged_ms is not None:
            local_player['underAttack'] = (
                captured_at_ms >= last_damaged_ms
                and (captured_at_ms - last_damaged_ms) <= _UNDER_ATTACK_TTL_MS
            )
        return {
            'schema': 'marker_snapshot_v1',
            'revision': self.revision,
            'capturedAtMs': captured_at_ms,
            'zone': {
                'mapId': self.map_id,
                'name': self.zone_name,
                'sessionId': self.zone_session_id,
                'mapAsset': self.map_asset,
                'bounds': dict(self.bounds),
            },
            'localPlayer': local_player,
            'players': _snapshot_bucket(self.players, 'player'),
            'resources': _snapshot_bucket(self.resources, 'resource'),
            'mobs': _snapshot_bucket(self.mobs, 'mob'),
            'chests': _snapshot_bucket(self.chests, 'chest'),
            'objects': _snapshot_objects(self.objects),
            'inventory': _snapshot_inventory(self.inventory),
            'combat': _snapshot_combat(self.combat, captured_at_ms),
        }


class MobileDomainRouter:
    """Routes the small Android-safe event subset into :class:`MobileRadarState`."""

    def __init__(self, state: MobileRadarState | None = None, *, clock_ms: Callable[[], int] | None = None, catalog_json: str | None = None, market_watch: MarketWatch | None = None) -> None:
        self._clock_ms = clock_ms if clock_ms else _system_clock_ms
        self.state = state if state else MobileRadarState(clock_ms=self._clock_ms)
        self.market_watch = market_watch if market_watch is not None else MARKET_WATCH
        catalog = _parse_mobile_catalog(catalog_json)
        self._catalog_maps = catalog.maps
        self._resource_types = catalog.resource_types
        self._mob_avatars = catalog.mob_avatars
        self._item_icons = catalog.item_icons
        self._player_guid_keys: dict[str, int] = {}
        self._pending_equipment: tuple[str, int, int] | None = None
        self._item_objects: dict[int, int] = {}
        self._slot_items: dict[int, int] = {}
        self._object_amounts: dict[int, int] = {}
        self._item_totals: dict[int, int] = {}
        self._item_baseline_until_ms: int | None = None

    def dispatch(self, event: RadarEvent) -> bool:
        self._observe_market_event(event)
        before = self.state.revision
        if self._route_normalized(event):
            self.state.revision += 1
        return self.state.revision != before

    def _observe_market_event(self, event: object) -> None:
        """Record an event that may carry market data, when the watch is on."""
        watch = getattr(self, "market_watch", None)
        if watch is None or not isinstance(event, RadarEvent):
            return None
        try:
            watch.observe(
                event.kind,
                event.code,
                event.parameters,
                zone=self._market_zone(),
            )
        except Exception:
            return None
        return None

    def _market_zone(self) -> str | None:
        """Return the current zone name or map id for a market reply."""
        name = self.state.zone_name
        if isinstance(name, str) and name:
            return name
        map_id = self.state.map_id
        if isinstance(map_id, str) and map_id:
            return map_id
        return None

    def cleanup(self, *, now_ms: int | None = None) -> bool:
        before = self.state.revision
        if now_ms is None:
            now = _safe_clock_value(self._clock_ms)
        else:
            now = _safe_timestamp(now_ms)
        if now is None:
            return False
        if self._expire_entities(now):
            self.state.revision += 1
        return self.state.revision != before

    def _route_normalized(self, event: RadarEvent) -> bool:
        if not isinstance(event, RadarEvent):
            return False
        parameters = _normalize_parameters(event.parameters)
        if parameters is None:
            return False
        routed_code = _resolved_code(event.kind, event.code, parameters)
        if routed_code is None:
            return False
        now = _safe_clock_value(self._clock_ms)
        if now is None:
            self._pending_equipment = None
            return False
        if event.kind == 'response':
            if routed_code == 2:
                return self._join(parameters)
            if routed_code == 41:
                return self._transition(parameters.get(0))
            if routed_code == 143:
                return self._equipment_response(parameters, event.metadata, now)
            return False
        if event.kind == 'request':
            if routed_code == 22:
                return self._set_local_position(parameters.get(1))
            if routed_code == 143:
                self._equipment_request(parameters, now)
            return False
        if event.kind != 'event':
            return False
        entity_id = _entity_id(parameters.get(0))
        if routed_code == 1:
            return self._remove_everywhere(entity_id)
        if routed_code == 3:
            return self._move(entity_id, parameters, event.metadata, now)
        if routed_code in _HEALTH_EVENT_CODES:
            return self._health(routed_code, entity_id, parameters, now)
        if routed_code == 29:
            return self._player_spawn(entity_id, parameters, event.metadata, now)
        if routed_code in (30, 32):
            return self._new_item(entity_id, parameters, now)
        if routed_code == 26:
            return self._inventory_put(entity_id, parameters, now)
        if routed_code == 27:
            return self._inventory_delete(entity_id)
        if routed_code == 90:
            return self._equipment(entity_id, parameters, now)
        if routed_code == 211:
            return self._mounted(entity_id, parameters, now)
        if routed_code == 39:
            return self._resource_list(parameters, now)
        if routed_code == 40:
            return self._resource(entity_id, parameters, now)
        if routed_code == 46:
            return self._resource_state(entity_id, parameters, now)
        if routed_code == 123:
            return self._mob(entity_id, parameters, now)
        if routed_code == 8:
            return self._energy(parameters, now)
        if routed_code == 14:
            return self._cast_start(parameters, now)
        if routed_code == 18:
            return self._cast_finished(parameters, now)
        if routed_code == 19:
            return self._cast_spell(parameters, now)
        if routed_code == 60:
            return self._harvest_cancel(now)
        if routed_code == 164:
            return self._died(entity_id, now)
        if routed_code in (165, 166):
            return self._disabled(routed_code, entity_id, parameters, now)
        if routed_code == 249:
            return self._spell_cooldown(parameters, now)
        if routed_code == 277:
            return self._in_combat(parameters, now)
        if routed_code == 47:
            return self._touch_bucket('mobs', entity_id, now)
        if routed_code == 361:
            return self._object(entity_id, parameters.get(1), parameters.get(4), 'fishing', now)
        if routed_code == 358:
            return self._remove_object_kind(entity_id, 'fishing')
        if routed_code == 393:
            return self._chest(entity_id, parameters, now)
        if routed_code == 532:
            return self._object(entity_id, parameters.get(2), parameters.get(4), 'caged', now)
        if routed_code == 533:
            return self._remove_object_kind(entity_id, 'caged')
        return False

    def _join(self, parameters: Mapping[int, Any]) -> bool:
        changed = False
        player_id = _entity_id(parameters.get(0))
        map_id = _text(parameters.get(8))
        position = _position(parameters.get(9))
        if map_id is not None:
            changed = self._set_zone(map_id)
        if player_id is not None and (
            self.state.local_player_id != player_id or self.state.local_player.get('id') != player_id
        ):
            self.state.local_player_id = player_id
            self.state.local_player = {**self.state.local_player, 'id': player_id}
            changed = True
        if position is not None:
            # _set_local_values returns bool, use call with unpacked position
            result = self._set_local_values(*position)
            changed = result or changed
        return changed

    def _transition(self, map_id: Any) -> bool:
        normalized = _text(map_id)
        if normalized is not None:
            return self._set_zone(normalized)
        return False

    def _set_zone(self, map_id: str) -> bool:
        if self.state.map_id == map_id:
            return False
        self.state.map_id = map_id
        catalog_entry = self._catalog_maps.get(map_id)
        if catalog_entry is not None:
            name = catalog_entry['name']
        else:
            name = map_id
        self.state.zone_name = name
        if catalog_entry is not None:
            asset = catalog_entry['asset']
        else:
            asset = None
        self.state.map_asset = asset
        bounds = dict(catalog_entry['bounds']) if catalog_entry is not None else dict(_FALLBACK_ZONE_BOUNDS)
        self.state.bounds = bounds
        self.state.zone_session_id += 1
        self.state.local_player_id = None
        self.state.local_player = {
            'x': float(self.state.local_player.get('x', 0.0)),
            'y': float(self.state.local_player.get('y', 0.0)),
        }
        for name in _BUCKET_NAMES:
            getattr(self.state, name).clear()
        self._player_guid_keys.clear()
        self._pending_equipment = None
        self.state.combat = {}
        return True

    def _set_local_position(self, value: Any) -> bool:
        position = _position(value)
        if position is not None:
            return self._set_local_values(*position)
        return False

    def _set_local_values(self, x: float, y: float) -> bool:
        if self.state.local_player.get('x') == x and self.state.local_player.get('y') == y:
            return False
        self.state.local_player = {**self.state.local_player, 'x': x, 'y': y}
        return True

    def _move(self, entity_id: int | None, parameters: Mapping[int, Any], metadata: Mapping[str, Any], now: int) -> bool:
        if entity_id is None:
            return False
        x = parameters.get(4)
        y = parameters.get(5)
        position = _position((x, y))
        if position is None:
            return False
        changed = False
        for bucket_name in ('mobs', 'resources', 'chests', 'objects'):
            bucket = getattr(self.state, bucket_name)
            if entity_id in bucket:
                if self._upsert(bucket_name, entity_id, {**bucket[entity_id], 'x': position[0], 'y': position[1], 'last_seen_ms': now}):
                    changed = True
        source = _metadata_value(metadata, 'position_source')
        if is_trusted_player_position_source(source) and is_plausible_player_position(x, y):
            old = self.state.players.get(entity_id, {})
            entity = {**old, 'id': entity_id, 'x': position[0], 'y': position[1], 'last_seen_ms': now}
            if self._upsert('players', entity_id, entity):
                changed = True
        return changed

    def _player_spawn(self, entity_id: int | None, parameters: Mapping[int, Any], metadata: Mapping[str, Any], now: int) -> bool:
        if entity_id is None:
            return False
        old = self.state.players.get(entity_id, {})
        entity = {**old, 'id': entity_id, 'last_seen_ms': now}
        label = _text(parameters.get(1))
        if label is not None:
            entity['label'] = label
        guild = _text(parameters.get(8))
        if guild is not None:
            entity['guild'] = guild
        equipment = _equipment_values(parameters.get(40))
        if equipment is None:
            equipment = _equipment_values(parameters.get(38))
        if equipment is not None:
            entity['equipment'] = equipment
            entity['equipment_icons'] = self._equipment_icons(equipment)
        source = _metadata_value(metadata, 'position_source')
        spawn = _metadata_value(metadata, 'spawn_position')
        if is_trusted_player_spawn_position_source(source):
            position = _position_from_mapping(spawn)
            if position is not None and is_plausible_player_position(*position):
                entity['x'], entity['y'] = position
        changed = self._upsert('players', entity_id, entity)
        guid_key = _guid_key(parameters.get(7))
        if guid_key is not None and entity_id in self.state.players:
            # prune old guid keys mapping to this entity_id? Actually keep only one per entity
            self._player_guid_keys = {k: v for k, v in self._player_guid_keys.items() if v != entity_id}
            self._player_guid_keys[guid_key] = entity_id
        return changed

    def _equipment_request(self, parameters: Mapping[int, Any], now: int) -> None:
        self._pending_equipment = None
        if now is None:
            return None
        guid_key = _guid_key(parameters.get(0))
        if guid_key is None:
            return None
        if not isinstance(parameters.get(1), bool):
            return None
        entity_id = self._player_guid_keys.get(guid_key)
        if entity_id is None:
            return None
        if entity_id not in self.state.players:
            return None
        self._pending_equipment = (guid_key, self.state.zone_session_id, now)
        return None

    def _equipment_response(self, parameters: Mapping[int, Any], metadata: Mapping[str, Any], now: int) -> bool:
        pending = self._pending_equipment
        self._pending_equipment = None
        return_code = _metadata_value(metadata, 'return_code')
        if pending is None or now is None or not isinstance(return_code, int) or return_code != 0:
            return False
        guid_key, session_id, requested_at = pending
        if session_id != self.state.zone_session_id:
            return False
        if now < requested_at:
            return False
        if now - requested_at > _EQUIPMENT_RESPONSE_TTL_MS:
            return False
        if _guid_key(parameters.get(0)) != guid_key:
            return False
        if not _inspect_equipment_ids(parameters.get(1)):
            return False
        item_power = _item_power(parameters.get(3))
        entity_id = self._player_guid_keys.get(guid_key)
        if item_power is None or entity_id is None or entity_id not in self.state.players:
            return False
        return self._upsert('players', entity_id, {**self.state.players[entity_id], 'item_power': item_power, 'last_seen_ms': now})

    def _health(self, code: int, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        if entity_id is None:
            return False
        values = None
        health = None
        normalized = None
        max_health = None
        if code == 7:
            values = parameters.get(3)
            if isinstance(values, list) and values:
                health = values[0]
            else:
                health = None
        elif code == 91:
            health = parameters.get(2)
        else:
            health = parameters.get(3)
        normalized = _health(health)
        if normalized is None:
            return False
        if code == 91:
            max_health = _health(parameters.get(3))
        else:
            max_health = None
        changed = False
        if self.state.local_player_id is not None and entity_id == self.state.local_player_id:
            damage_event = code in _DAMAGE_EVENT_CODES
            if self._update_local_health(normalized, max_health, now, damage_event=damage_event):
                changed = True
            if damage_event and self._record_damage_attacker(parameters, now):
                changed = True
        for bucket_name in ('players', 'mobs'):
            bucket = getattr(self.state, bucket_name)
            if entity_id not in bucket:
                continue
            if bucket_name == 'mobs' and normalized <= 0:
                combat = self._combat()
                dead = combat.get('dead')
                if not isinstance(dead, dict):
                    dead = {}
                    combat['dead'] = dead
                if dead.get(entity_id) != now:
                    dead[entity_id] = now
                    changed = True
                if self._remove_from(bucket_name, entity_id):
                    changed = True
                continue
            entity = {**bucket[entity_id], 'health': normalized, 'last_seen_ms': now}
            if bucket_name == 'players' and max_health is not None:
                entity['max_health'] = max_health
            if self._upsert(bucket_name, entity_id, entity):
                changed = True
        return changed

    def _update_local_health(self, health: float, max_health: float | None, now: int, *, damage_event: bool = True) -> bool:
        previous_health = _health(self.state.local_player.get('health'))
        dropped = previous_health is not None and health < previous_health
        updated = {**self.state.local_player, 'health': health}
        if max_health is not None:
            updated['maxHealth'] = max_health
        # Only a health update event that lowers the value is damage. The
        # regeneration event reports other numbers, so it never starts combat,
        # and a lower number from it is not your health.
        if dropped and damage_event:
            updated['lastDamagedMs'] = now
            updated['underAttack'] = True
        elif dropped and previous_health is not None:
            updated['health'] = previous_health
        elif updated.get('underAttack') is True:
            last_damaged_ms = _safe_timestamp(updated.get('lastDamagedMs'))
            if last_damaged_ms is None or now - last_damaged_ms > _UNDER_ATTACK_TTL_MS:
                updated['underAttack'] = False
        if updated == self.state.local_player:
            return False
        self.state.local_player = updated
        return True

    def _equipment(self, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        values = _equipment_values(parameters.get(2))
        if entity_id is None or values is None or entity_id not in self.state.players:
            return False
        return self._upsert('players', entity_id, {**self.state.players[entity_id], 'equipment': values, 'equipment_icons': self._equipment_icons(values), 'last_seen_ms': now})

    def _combat(self) -> dict[str, Any]:
        """Return the mutable combat feed state of the local player."""
        if not isinstance(self.state.combat, dict):
            self.state.combat = {}
        return self.state.combat

    def _local_id(self) -> int | None:
        local_id = self.state.local_player_id
        if local_id is not None:
            return local_id
        return _entity_id(self.state.local_player.get('id'))

    def _record_damage_attacker(self, parameters: Mapping[int, Any], now: int) -> bool:
        """Remember the mob or player id that a damage event names."""
        local_id = self._local_id()
        candidate: int | None = None
        for key in (1, 2, 4, 5):
            value = _entity_id(parameters.get(key))
            if value is None or value == local_id:
                continue
            if value in self.state.mobs or value in self.state.players:
                candidate = value
                break
        if candidate is None:
            return False
        combat = self._combat()
        attackers = combat.get('attackers')
        if not isinstance(attackers, dict):
            attackers = {}
            combat['attackers'] = attackers
        attackers[candidate] = now
        changed = combat.get('last_attacker_id') != candidate
        combat['last_attacker_id'] = candidate
        return changed

    def _energy(self, parameters: Mapping[int, Any], now: int) -> bool:
        """Event 8 EnergyUpdate: current and maximum energy."""
        local_id = self._local_id()
        first = parameters.get(0)
        second = parameters.get(1)
        third = parameters.get(2)
        if local_id is not None and first == local_id:
            current, maximum = second, third
        elif first in self.state.players or first in self.state.mobs:
            # Energy of another entity is not used.
            return False
        elif first is None:
            current, maximum = second, third
        else:
            # No entity id: parameters are current and maximum.
            current, maximum = first, second
        energy = _finite_number(current, _MAX_ENERGY_VALUE)
        if energy is None:
            return False
        combat = self._combat()
        changed = combat.get('energy') != energy
        combat['energy'] = energy
        energy_max = _finite_number(maximum, _MAX_ENERGY_VALUE)
        if energy_max is not None and energy_max > 0:
            if combat.get('max_energy') != energy_max:
                combat['max_energy'] = energy_max
                changed = True
        return changed

    def _spell_cooldown(self, parameters: Mapping[int, Any], now: int) -> bool:
        """Event 249 SpellCooldownUpdate: slot and cooldown in seconds."""
        slot = _bounded_int(parameters.get(0), 0, 64)
        seconds = _finite_number(parameters.get(1), _MAX_COOLDOWN_SECONDS)
        if slot is None or seconds is None:
            alt_slot = _bounded_int(parameters.get(1), 0, 64)
            alt_seconds = _finite_number(parameters.get(2), _MAX_COOLDOWN_SECONDS)
            if alt_slot is not None and alt_seconds is not None:
                slot, seconds = alt_slot, alt_seconds
            else:
                return False
        combat = self._combat()
        cooldowns = combat.get('cooldowns')
        if not isinstance(cooldowns, dict):
            cooldowns = {}
            combat['cooldowns'] = cooldowns
        ready_at = now + int(max(0.0, seconds) * 1000)
        if cooldowns.get(slot) == ready_at:
            return False
        cooldowns[slot] = ready_at
        return True

    def _cast_start(self, parameters: Mapping[int, Any], now: int) -> bool:
        """Event 14 CastStart: local cast, or an enemy cast to interrupt."""
        caster = _entity_id(parameters.get(0))
        spell = _bounded_int(parameters.get(1), 0, _MAX_ENTITY_ID)
        target = _entity_id(parameters.get(2))
        local_id = self._local_id()
        dangerous = any(
            value is True for key, value in parameters.items() if key != 0
        )
        if target is None or (local_id is not None and target == local_id):
            dangerous = True
        record = {
            'caster_id': caster,
            'spell_id': spell,
            'target_id': target,
            'started_ms': now,
            'dangerous': bool(dangerous),
        }
        combat = self._combat()
        is_local = (caster == local_id) if local_id is not None else caster is None
        if is_local:
            combat['casting'] = record
            combat.pop('enemy_cast', None)
        else:
            combat['enemy_cast'] = record
        return True

    def _cast_finished(self, parameters: Mapping[int, Any], now: int) -> bool:
        """Event 18 CastFinished: the cast ended."""
        caster = _entity_id(parameters.get(0))
        combat = self._combat()
        changed = False
        casting = combat.get('casting')
        if isinstance(casting, dict) and (caster is None or casting.get('caster_id') == caster):
            combat.pop('casting', None)
            changed = True
        enemy_cast = combat.get('enemy_cast')
        if isinstance(enemy_cast, dict) and (caster is None or enemy_cast.get('caster_id') == caster):
            combat.pop('enemy_cast', None)
            changed = True
        if combat.get('cast_finished_ms') != now:
            combat['cast_finished_ms'] = now
            changed = True
        return changed

    def _cast_spell(self, parameters: Mapping[int, Any], now: int) -> bool:
        """Event 19 CastSpell: remember the last spell cast."""
        combat = self._combat()
        record = {
            'caster_id': _entity_id(parameters.get(0)),
            'spell_id': _bounded_int(parameters.get(1), 0, _MAX_ENTITY_ID),
            'target_id': _entity_id(parameters.get(2)),
            'at_ms': now,
        }
        if combat.get('last_spell_cast') == record:
            return False
        combat['last_spell_cast'] = record
        return True

    def _harvest_cancel(self, now: int) -> bool:
        """Event 60 HarvestCancel: the harvest was cancelled."""
        combat = self._combat()
        if combat.get('harvest_cancelled_ms') == now:
            return False
        combat['harvest_cancelled_ms'] = now
        return True

    def _died(self, entity_id: int | None, now: int) -> bool:
        """Event 164 Died: the entity is dead and leaves the marker buckets."""
        if entity_id is None:
            return False
        combat = self._combat()
        dead = combat.get('dead')
        if not isinstance(dead, dict):
            dead = {}
            combat['dead'] = dead
        dead[entity_id] = now
        self._remove_from('mobs', entity_id)
        self._remove_from('players', entity_id)
        return True

    def _disabled(self, code: int, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        """Events 165 and 166: local player is stunned or knocked down."""
        local_id = self._local_id()
        if entity_id is not None and local_id is not None and entity_id != local_id:
            return False
        seconds = _finite_number(parameters.get(1), 60.0)
        default_ms = _STUN_DEFAULT_MS if code == 165 else _KNOCKDOWN_DEFAULT_MS
        duration_ms = int(seconds * 1000) if seconds is not None and seconds > 0 else default_ms
        combat = self._combat()
        key = 'stunned_until_ms' if code == 165 else 'knocked_down_until_ms'
        until = now + duration_ms
        if combat.get(key) == until:
            return False
        combat[key] = until
        return True

    def _in_combat(self, parameters: Mapping[int, Any], now: int) -> bool:
        """Event 277 InCombatStateUpdate: the local combat flag."""
        value: bool | None = None
        for key in (1, 0):
            candidate = parameters.get(key)
            if isinstance(candidate, bool):
                value = candidate
                break
        if value is None:
            for candidate in parameters.values():
                if isinstance(candidate, bool):
                    value = candidate
                    break
        if value is None:
            return False
        combat = self._combat()
        changed = combat.get('in_combat') is not value or combat.get('in_combat_ms') != now
        combat['in_combat'] = value
        combat['in_combat_ms'] = now
        return changed

    def _mounted(self, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        mounted = parameters.get(11)
        if entity_id is None or not isinstance(mounted, bool):
            return False
        changed = False
        if entity_id in self.state.players:
            if self._upsert('players', entity_id, {**self.state.players[entity_id], 'mounted': mounted, 'last_seen_ms': now}):
                changed = True
        # Keep the mount flag on the local player too, so it stays in the
        # snapshot when the players bucket has no entry for it.
        if entity_id == self.state.local_player_id or entity_id == self.state.local_player.get('id'):
            if self.state.local_player.get('mounted') is not mounted:
                self.state.local_player = {**self.state.local_player, 'mounted': mounted}
                changed = True
        return changed

    def _resource_list(self, parameters: Mapping[int, Any], now: int) -> bool:
        values = parameters.get(0)
        if all(key in parameters for key in (0, 1, 2, 3, 4)):
            ids = _bounded_number_array(values, maximum=_MAX_ENTITY_ID)
            types = _bounded_number_array(parameters.get(1), maximum=_MAX_ENTITY_ID)
            tiers = _bounded_number_array(parameters.get(2), maximum=12)
            sizes = _bounded_number_array(parameters.get(4), maximum=1000000)
            positions = parameters.get(3)
            if ids is not None and types is not None and tiers is not None and sizes is not None and type(positions) is list:
                return self._store_batch_resources(ids, types, tiers, sizes, positions, now)
        if type(values) is not list:
            return False
        if not all(type(v) is dict for v in values):
            return False
        changed = False
        for value in values[:_MAX_ENTITIES]:
            normalized = _normalize_parameters(value)
            if normalized is None:
                continue
            if self._resource(_entity_id(normalized.get(0)), normalized, now):
                changed = True
        return changed

    def _store_batch_resources(self, ids: list[int], types: list[int], tiers: list[int], sizes: list[int], positions: list[Any], now: int) -> bool:
        changed = False
        for index, entity_id in enumerate(ids[:_MAX_ENTITIES]):
            position_index = index * 2
            if position_index + 1 >= len(positions):
                continue
            type_id = types[index] if index < len(types) else None
            tier = tiers[index] if index < len(tiers) else None
            x = positions[position_index]
            y = positions[position_index + 1]
            size = sizes[index] if index < len(sizes) else None
            resource_parameters = {0: entity_id, 5: type_id, 7: tier, 8: [x, y], 10: size, 11: 0}
            if self._resource(entity_id, resource_parameters, now, amount=size):
                changed = True
        return changed

    def _resource(self, entity_id: int | None, parameters: Mapping[int, Any], now: int, *, amount: int | None = None) -> bool:
        position = _position(parameters.get(8))
        if entity_id is None or position is None:
            return False
        entity = {'id': entity_id, 'x': position[0], 'y': position[1], 'last_seen_ms': now}
        tier = _bounded_int(parameters.get(7), 0, 12)
        enchantment = _bounded_int(parameters.get(11), 0, 4)
        resource_type_id = _bounded_int(parameters.get(5), 0, _MAX_ENTITY_ID)
        family = self._resource_family(resource_type_id)
        if family is not None:
            entity['type'] = family
        if tier is not None:
            entity['tier'] = tier
        if enchantment is not None:
            entity['enchantment'] = enchantment
        if amount is not None:
            entity['amount'] = max(0, int(amount))
        return self._upsert('resources', entity_id, entity)

    def _resource_state(self, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        if entity_id is None or entity_id not in self.state.resources:
            return False
        size = _bounded_int(parameters.get(1), 0, 1000000)
        if size is None:
            return False
        if size == 0:
            return self._remove_from('resources', entity_id)
        entity = {**self.state.resources[entity_id], 'amount': size, 'last_seen_ms': now}
        enchantment = _bounded_int(parameters.get(2), 0, 4)
        if enchantment is not None:
            entity['enchantment'] = enchantment
        return self._upsert('resources', entity_id, entity)

    def _mob(self, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        if entity_id is None:
            return False
        position = _position(parameters.get(7))
        entity = {**self.state.mobs.get(entity_id, {}), 'id': entity_id, 'last_seen_ms': now}
        if position is not None:
            entity['x'], entity['y'] = position
        type_id = _bounded_int(parameters.get(1), 0, _MAX_ENTITY_ID)
        if type_id is not None:
            entity['type'] = f'mob:{type_id}'
            entity.pop('icon', None)
            avatar_index = type_id - 16
            if 0 <= avatar_index < len(self._mob_avatars):
                icon = self._mob_avatars[avatar_index]
                if icon is not None:
                    entity['icon'] = icon
        label = _text(parameters.get(32)) or _text(parameters.get(31))
        if label is not None:
            entity['label'] = label
        health = _health(parameters.get(2))
        if health is not None:
            entity['health'] = health
        enchantment = _bounded_int(parameters.get(33), 0, 4)
        if enchantment is not None:
            entity['enchantment'] = enchantment
        return self._upsert('mobs', entity_id, entity)

    def _resource_family(self, type_id: int | None) -> str | None:
        if type_id is None:
            return None
        for first, last, family in self._resource_types:
            if first <= type_id <= last:
                return family
        return None

    def _equipment_icons(self, equipment: list[int]) -> list[str | None]:
        return [self._item_icons[item_id] if item_id < len(self._item_icons) else None for item_id in equipment[:_MAX_EQUIPMENT_ICON_SLOTS]]

    def _new_item(self, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        """Add the new stack total of an item to the inventory totals.

        The game repeats this event for the same item object and sends the new
        stack total, so only the difference is added. The first burst after the
        relay starts is the inventory the player already had, so it is used as
        the starting point and is not counted as gathered.
        """
        if entity_id is None:
            return False
        item_id = _bounded_int(parameters.get(1), 0, _MAX_ITEM_ID)
        if item_id is None:
            return False
        amount = _bounded_int(parameters.get(2), 1, _MAX_ITEM_AMOUNT) or 1
        if self._item_baseline_until_ms is None:
            self._item_baseline_until_ms = now + _ITEM_BASELINE_MS
        self._item_objects[entity_id] = item_id
        if len(self._item_objects) > _MAX_PENDING_ITEMS * 4:
            for stale in list(self._item_objects)[: _MAX_PENDING_ITEMS]:
                del self._item_objects[stale]
                self._object_amounts.pop(stale, None)
        known_total = self._item_totals.get(item_id)
        counted = self._object_amounts.get(entity_id)
        if counted is None:
            if known_total is not None and amount == known_total:
                # A zone change repeats the same stack with a new object id.
                counted = amount
            elif now <= self._item_baseline_until_ms:
                counted = amount
            elif known_total is not None:
                counted = known_total
            else:
                counted = 0
        increment = amount - counted
        self._item_totals[item_id] = max(known_total or 0, amount)
        if len(self._item_totals) > _MAX_INVENTORY_ITEMS * 4:
            del self._item_totals[next(iter(self._item_totals))]
        if increment <= 0:
            self._object_amounts[entity_id] = counted
            return False
        self._object_amounts[entity_id] = amount
        entry = self.state.inventory.get(
            item_id, {'item_id': item_id, 'amount': 0, 'name': self._item_name(item_id)}
        )
        entry = {**entry, 'amount': entry['amount'] + increment, 'last_at_ms': now}
        self.state.inventory[item_id] = entry
        if len(self.state.inventory) > _MAX_INVENTORY_ITEMS:
            oldest = min(
                self.state.inventory,
                key=lambda key: self.state.inventory[key].get('last_at_ms', 0),
            )
            del self.state.inventory[oldest]
        return True

    def _inventory_put(
        self, entity_id: int | None, parameters: Mapping[int, Any], now: int
    ) -> bool:
        """Remember which item sits in which slot.

        The stack totals come from the new item events. A put for an item the
        relay never saw before is counted as one unit.
        """
        if entity_id is None:
            return False
        # The server leaves the slot out for slot 0.
        slot_value = parameters.get(1)
        slot = 0 if slot_value is None else _bounded_int(slot_value, 0, _MAX_INVENTORY_SLOTS)
        known_item = self._item_objects.get(entity_id)
        item_id = known_item
        if item_id is None and slot is not None:
            item_id = self._slot_items.get(slot)
        if item_id is None:
            return False
        if slot is not None:
            self._slot_items[slot] = item_id
            if len(self._slot_items) > _MAX_INVENTORY_SLOTS:
                del self._slot_items[next(iter(self._slot_items))]
        if known_item is not None:
            return False
        entry = self.state.inventory.get(
            item_id, {'item_id': item_id, 'amount': 0, 'name': self._item_name(item_id)}
        )
        entry = {**entry, 'amount': entry['amount'] + 1, 'last_at_ms': now}
        self.state.inventory[item_id] = entry
        return True

    def _inventory_delete(self, entity_id: int | None) -> bool:
        """Forget an item object that left the inventory."""
        if entity_id is None:
            return False
        self._item_objects.pop(entity_id, None)
        self._object_amounts.pop(entity_id, None)
        return False

    def _item_name(self, item_id: int) -> str | None:
        if 0 <= item_id < len(self._item_icons):
            return self._item_icons[item_id]
        return None

    def _chest(self, entity_id: int | None, parameters: Mapping[int, Any], now: int) -> bool:
        position = _position(parameters.get(1))
        label = _text(parameters.get(4)) or _text(parameters.get(3))
        if entity_id is None or position is None or label is None:
            return False
        entity = {'id': entity_id, 'x': position[0], 'y': position[1], 'type': label, 'last_seen_ms': now}
        rarity = _bounded_int(parameters.get(5), 0, 10)
        if rarity is not None:
            entity['rarity'] = rarity
        return self._upsert('chests', entity_id, entity)

    def _object(self, entity_id: int | None, raw_position: Any, raw_type: Any, kind: str, now: int) -> bool:
        position = _position(raw_position)
        object_type = _text(raw_type)
        if entity_id is None or position is None or object_type is None:
            return False
        return self._upsert('objects', entity_id, {'id': entity_id, 'kind': kind, 'type': object_type, 'x': position[0], 'y': position[1], 'last_seen_ms': now})

    def _touch_bucket(self, bucket_name: str, entity_id: int | None, now: int) -> bool:
        if entity_id is None:
            return False
        bucket = getattr(self.state, bucket_name)
        if entity_id not in bucket:
            return False
        return self._upsert(bucket_name, entity_id, {**bucket[entity_id], 'last_seen_ms': now})

    def _remove_everywhere(self, entity_id: int | None) -> bool:
        if entity_id is None:
            return False
        changed = False
        for bucket_name in _BUCKET_NAMES:
            if self._remove_from(bucket_name, entity_id):
                changed = True
        self._player_guid_keys = {k: v for k, v in self._player_guid_keys.items() if v != entity_id}
        self._prune_player_references()
        return changed

    def _remove_object_kind(self, entity_id: int | None, kind: str) -> bool:
        if entity_id is None:
            return False
        entity = self.state.objects.get(entity_id)
        if entity is None:
            return False
        if entity.get('kind') != kind:
            return False
        return self._remove_from('objects', entity_id)

    def _remove_from(self, bucket_name: str, entity_id: int | None) -> bool:
        if entity_id is None:
            return False
        bucket = getattr(self.state, bucket_name)
        if entity_id not in bucket:
            return False
        del bucket[entity_id]
        return True

    def _upsert(self, bucket_name: str, entity_id: int, entity: dict[str, Any]) -> bool:
        bucket = getattr(self.state, bucket_name)
        candidate = _bounded_entity(entity)
        if candidate is None:
            return False
        previous = bucket.get(entity_id)
        if previous == candidate:
            return False
        if previous is None and len(bucket) >= _MAX_ENTITIES and entity_id > max(bucket):
            return False
        bucket[entity_id] = candidate
        if len(bucket) > _MAX_ENTITIES:
            del bucket[max(bucket)]
        if bucket_name == 'players':
            self._prune_player_references()
        return True

    def _expire_entities(self, now: int) -> bool:
        changed = False
        if self.state.local_player.get('underAttack') is True:
            last_damaged_ms = _safe_timestamp(self.state.local_player.get('lastDamagedMs'))
            if last_damaged_ms is None or now - last_damaged_ms > _UNDER_ATTACK_TTL_MS:
                self.state.local_player = {**self.state.local_player, 'underAttack': False}
                changed = True
        local_x, local_y = _local_player_position(self.state.local_player)
        for bucket_name in ('players', 'mobs'):
            bucket = getattr(self.state, bucket_name)
            stale = [
                entity_id
                for entity_id, entity in bucket.items()
                if now - entity['last_seen_ms'] > _still_entity_ttl_ms(entity, local_x, local_y)
            ]
            for entity_id in stale:
                del bucket[entity_id]
            if stale:
                changed = True
        for bucket_name, ttl_ms in (('chests', _OBJECT_TTL_MS), ('objects', _OBJECT_TTL_MS), ('resources', _RESOURCE_TTL_MS)):
            bucket = getattr(self.state, bucket_name)
            stale = [entity_id for entity_id, entity in bucket.items() if now - entity['last_seen_ms'] > ttl_ms]
            for entity_id in stale:
                del bucket[entity_id]
            if stale:
                changed = True
        self._prune_player_references()
        return changed

    def _prune_player_references(self) -> None:
        active_ids = set(self.state.players)
        self._player_guid_keys = {k: v for k, v in self._player_guid_keys.items() if v in active_ids}
        if self._pending_equipment is not None and self._pending_equipment[0] not in self._player_guid_keys:
            self._pending_equipment = None


class AndroidPhotonAdapter:
    """Own per-flow Photon processors and expose safe marker snapshots to Android."""

    def __init__(self, processor_factory: Callable[..., RelayPhotonProcessor] = RelayPhotonProcessor, *, clock_ms: Callable[[], int] | None = None, catalog_json: str | None = None, cleanup_interval_ms: int = 1000, event_hook: Callable[[dict[str, Any]], None] | None = None) -> None:
        if not isinstance(cleanup_interval_ms, int) or not 1 <= cleanup_interval_ms <= _MAX_CLEANUP_INTERVAL_MS:
            raise ValueError('invalid cleanup interval')
        self._clock_ms = clock_ms if clock_ms else _system_clock_ms
        self._router = MobileDomainRouter(clock_ms=self._clock_ms, catalog_json=catalog_json)
        self._event_hook = event_hook
        self._processor_factory = processor_factory
        self._processors: dict[str, RelayPhotonProcessor] = {}
        self._snapshot_revision = self._router.state.revision
        self._cleanup_interval_ms = cleanup_interval_ms
        self._last_cleanup_ms: int | None = None

    def open_flow(self, flow_id: str) -> None:
        self._validate_flow_id(flow_id)
        if flow_id in self._processors:
            raise ValueError('duplicate flow_id')
        if len(self._processors) >= _MAX_MOBILE_FLOWS:
            raise ValueError('flow capacity exceeded')
        def on_event(event: dict[str, Any]) -> None:
            self._on_event(event)
        def on_diagnostic(diagnostic: dict[str, Any]) -> None:
            self._on_diagnostic(diagnostic)
        processor = self._processor_factory(on_event=on_event, on_diagnostic=on_diagnostic, strict_transport=True, event_source='local_relay')
        self._processors[flow_id] = processor

    def process(self, flow_id: str, direction: str, payload: bytes | bytearray) -> dict[str, list[bytes] | str | None]:
        self._validate_flow_id(flow_id)
        if not isinstance(direction, str) or direction not in _MOBILE_FLOW_DIRECTIONS:
            raise ValueError('invalid direction')
        if type(payload) not in (bytes, bytearray):
            raise TypeError('payload must be bytes or bytearray')
        if len(payload) > _MAX_MOBILE_PAYLOAD_BYTES:
            raise ValueError('payload exceeds maximum size')
        processor = self._processors.get(flow_id)
        if processor is None:
            raise KeyError('unknown flow_id')
        watch = getattr(self._router, 'market_watch', None)
        if watch is not None:
            try:
                watch.note_packet()
            except Exception:
                pass
        try:
            outputs = processor.process_packets(direction=direction, payload=bytes(payload))
        except Exception:
            self._finalize_flow(flow_id, processor)
            raise
        if not isinstance(outputs, list) or any(type(item) is not bytes for item in outputs):
            raise TypeError('processor returned invalid payloads')
        self._cleanup_if_due()
        snapshot = self._snapshot_if_advanced()
        return {'payloads': outputs, 'snapshot': snapshot}

    def close_flow(self, flow_id: str) -> bool:
        self._validate_flow_id(flow_id)
        processor = self._processors.get(flow_id)
        if processor is None:
            return False
        self._finalize_flow(flow_id, processor)
        return True

    def _finalize_flow(self, flow_id: str, processor: RelayPhotonProcessor) -> None:
        if self._processors.get(flow_id) is not processor:
            return None
        del self._processors[flow_id]
        try:
            processor.finalize()
        except Exception:
            pass
        return None

    def _on_event(self, event: object) -> None:
        if not isinstance(event, dict):
            return None
        if self._event_hook is not None:
            try:
                self._event_hook(event)
            except Exception:
                pass
        kind = event.get('kind')
        code = event.get('code')
        parameters = event.get('parameters')
        metadata = event.get('metadata', {})
        source = event.get('source', 'local_relay')
        if not isinstance(kind, str) or not isinstance(code, int) or not isinstance(parameters, dict) or not isinstance(metadata, dict) or not isinstance(source, str):
            self._observe_dropped_event(kind, code, parameters)
            return None
        safe_metadata = _safe_mobile_metadata(metadata)
        self._router.dispatch(RadarEvent(kind=kind, code=code, parameters=dict(parameters), source=source[:_MAX_TEXT_LENGTH], metadata=safe_metadata))

    def _observe_dropped_event(self, kind: object, code: object, parameters: object) -> None:
        """Record an event that the adapter drops before the router sees it."""
        watch = getattr(self._router, 'market_watch', None)
        if watch is None:
            return None
        try:
            watch.observe(kind, code, parameters)
        except Exception:
            return None
        return None

    def _on_diagnostic(self, _diagnostic: object) -> None:
        """Discard diagnostics which may contain sensitive transport state."""
        return None

    def _cleanup_if_due(self) -> None:
        now = _safe_clock_value(self._clock_ms)
        if now is None:
            return None
        last_cleanup = self._last_cleanup_ms
        if last_cleanup is not None and now >= last_cleanup and now - last_cleanup < self._cleanup_interval_ms:
            return None
        self._last_cleanup_ms = now
        self._router.cleanup(now_ms=now)

    def _snapshot_if_advanced(self) -> str | None:
        revision = self._router.state.revision
        if revision <= self._snapshot_revision:
            return None
        self._snapshot_revision = revision
        return json.dumps(self._router.state.snapshot(), allow_nan=False, separators=(',', ':'), sort_keys=True)

    @staticmethod
    def _validate_flow_id(flow_id: object) -> None:
        if not isinstance(flow_id, str):
            raise TypeError('flow_id must be a string')
        if not flow_id or len(flow_id) > _MAX_TEXT_LENGTH:
            raise ValueError('invalid flow_id')


def _parse_mobile_catalog(catalog_json: str | None) -> MobileCatalog:
    if catalog_json is None:
        return MobileCatalog(maps={}, resource_types=_MOBILE_RESOURCE_TYPES, mob_avatars=(), item_icons=())
    if not isinstance(catalog_json, str) or not catalog_json or len(catalog_json.encode('utf-8')) > _MAX_MOBILE_CATALOG_BYTES:
        raise ValueError('invalid mobile catalog size')

    def reject_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate mobile catalog key')
            result[key] = value
        return result

    try:
        raw = json.loads(catalog_json, object_pairs_hook=reject_duplicate_pairs, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError('non-finite mobile catalog number')))
    except (json.JSONDecodeError, UnicodeError, ValueError) as exc:
        raise ValueError('invalid mobile catalog JSON') from exc
    expected_keys = {'maps', 'schema', 'itemIcons', 'mobAvatars', 'markerStyles', 'resourceTiers', 'resourceTypes', 'resourceFamilies', 'resourceEnchantments'}
    if not isinstance(raw, dict) or set(raw) != expected_keys or raw.get('schema') != 'phone_radar_catalog_v2':
        raise ValueError('invalid mobile catalog schema')
    if raw.get('markerStyles') != _MOBILE_MARKER_STYLES:
        raise ValueError('invalid mobile catalog marker styles')
    if list(raw.get('resourceFamilies')) != list(_MOBILE_RESOURCE_FAMILIES):
        raise ValueError('invalid mobile catalog resource families')
    if raw.get('resourceTiers') != [1, 8] or raw.get('resourceEnchantments') != [0, 4]:
        raise ValueError('invalid mobile catalog resource bounds')
    expected_resource_types = [{'family': f, 'first': a, 'last': b} for a, b, f in _MOBILE_RESOURCE_TYPES]
    if raw.get('resourceTypes') != expected_resource_types:
        raise ValueError('invalid mobile catalog resource types')
    mob_avatars = _parse_catalog_image_stems(raw.get('mobAvatars'), maximum=_MAX_MOBILE_MOB_AVATARS, label='mob avatars')
    item_icons = _parse_catalog_image_stems(raw.get('itemIcons'), maximum=_MAX_MOBILE_ITEM_ICONS, label='item icons')
    maps = raw.get('maps')
    if not isinstance(maps, list) or not maps or len(maps) > _MAX_MOBILE_CATALOG_MAPS:
        raise ValueError('invalid mobile catalog maps')
    catalog_maps: dict[str, dict[str, Any]] = {}
    previous_map_id: str | None = None
    for entry in maps:
        if not isinstance(entry, dict) or set(entry) != {'name', 'asset', 'mapId', 'bounds'}:
            raise ValueError('invalid mobile catalog map')
        map_id, name, asset, bounds = entry['mapId'], entry['name'], entry['asset'], entry['bounds']
        if not isinstance(map_id, str) or not map_id or len(map_id) > _MAX_TEXT_LENGTH or map_id in catalog_maps or (previous_map_id is not None and map_id <= previous_map_id):
            raise ValueError('invalid mobile catalog map identity')
        if not isinstance(name, str) or not name or len(name) > _MAX_TEXT_LENGTH:
            raise ValueError('invalid mobile catalog map identity')
        if asset is not None:
            if not isinstance(asset, str) or len(asset) > 160 or _MOBILE_CATALOG_ASSET.fullmatch(asset) is None:
                raise ValueError('invalid mobile catalog map asset')
        if not isinstance(bounds, list) or len(bounds) != 4 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in bounds) or bounds[0] >= bounds[2] or bounds[1] >= bounds[3] or any(abs(float(v)) > _MAX_ABSOLUTE_POSITION for v in bounds):
            raise ValueError('invalid mobile catalog map bounds')
        catalog_maps[map_id] = {'name': name, 'asset': asset, 'bounds': {'minX': float(bounds[0]), 'minY': float(bounds[1]), 'maxX': float(bounds[2]), 'maxY': float(bounds[3])}}
        previous_map_id = map_id
    return MobileCatalog(maps=catalog_maps, resource_types=_MOBILE_RESOURCE_TYPES, mob_avatars=mob_avatars, item_icons=item_icons)


def _parse_catalog_image_stems(value: Any, *, maximum: int, label: str) -> tuple[str | None, ...]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError(f'invalid mobile catalog {label}')
    for stem in value:
        if stem is None:
            continue
        if not isinstance(stem, str) or _MOBILE_CATALOG_IMAGE_STEM.fullmatch(stem) is None:
            raise ValueError(f'invalid mobile catalog {label}')
    return tuple(value)


def _normalize_parameters(parameters: object) -> dict[int, Any] | None:
    if not isinstance(parameters, dict):
        return None
    normalized: dict[int, Any] = {}
    try:
        items = parameters.items()
        for key, value in items:
            if isinstance(key, int):
                normalized_key = key
            elif isinstance(key, str) and key.isdecimal():
                normalized_key = int(key)
            else:
                continue
            if normalized_key in normalized and normalized[normalized_key] != value:
                return None
            normalized[normalized_key] = value
    except Exception:
        return None
    return normalized


def _safe_mobile_metadata(metadata: dict[object, object]) -> dict[str, object]:
    safe: dict[str, object] = {}
    position_source = metadata.get('position_source')
    if isinstance(position_source, str) and 0 < len(position_source) <= _MAX_TEXT_LENGTH:
        safe['position_source'] = position_source
    spawn_position = metadata.get('spawn_position')
    if isinstance(spawn_position, dict):
        position = _position_pair(spawn_position.get('x'), spawn_position.get('y'))
        if position is not None:
            safe['spawn_position'] = {'x': position[0], 'y': position[1]}
    return_code = metadata.get('return_code')
    if isinstance(return_code, int) and 0 <= return_code <= 65535:
        safe['return_code'] = return_code
    return safe


def _metadata_value(metadata: object, key: str) -> Any:
    if isinstance(metadata, dict):
        return metadata.get(key)
    return None


def _resolved_code(kind: object, observed: object, parameters: Mapping[int, Any]) -> int | None:
    if not isinstance(kind, str) or kind not in frozenset({'event', 'request', 'response'}):
        return None
    if not isinstance(observed, int) or not 0 <= observed <= 65535:
        return None
    # If parameters contains mapping for kind-specific key 252/253 use that else observed
    parameter_code = parameters.get(252 if kind == 'event' else 253)
    if parameter_code is None:
        return observed
    return _bounded_int(parameter_code, 0, 65535)


def _entity_id(value: Any) -> int | None:
    if isinstance(value, int) and 0 <= value <= _MAX_ENTITY_ID:
        return value
    if isinstance(value, str) and value.isdecimal():
        normalized = int(value)
        if normalized <= _MAX_ENTITY_ID:
            return normalized
    return None


def _position(value: Any) -> tuple[float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return _position_pair(value[0], value[1])
    return None


def _local_player_position(local_player: Mapping[str, Any]) -> tuple[float, float]:
    x = local_player.get('x')
    y = local_player.get('y')
    if type(x) in (int, float) and type(y) in (int, float):
        return (float(x), float(y))
    return (0.0, 0.0)


def _still_entity_ttl_ms(entity: Mapping[str, Any], local_x: float, local_y: float) -> int:
    """Return the lifetime of a player or mob marker with no update.

    A player or a mob that stands still sends no move event, so a marker near
    you stays until the game removes the entity. A marker far from you is
    dropped soon after its last update, because its position is stale.
    """
    x = entity.get('x')
    y = entity.get('y')
    if type(x) in (int, float) and type(y) in (int, float):
        if math.hypot(float(x) - local_x, float(y) - local_y) <= _PLAYER_MOB_NEAR_DISTANCE:
            return _PLAYER_MOB_NEAR_TTL_MS
    return _PLAYER_MOB_FAR_TTL_MS


def _position_from_mapping(value: Any) -> tuple[float, float] | None:
    if not isinstance(value, dict):
        return None
    return _position_pair(value.get('x'), value.get('y'))


def _position_pair(x: Any, y: Any) -> tuple[float, float] | None:
    if type(x) not in (int, float) or type(y) not in (int, float):
        return None
    x_value = float(x)
    y_value = float(y)
    if not math.isfinite(x_value) or not math.isfinite(y_value):
        return None
    if abs(x_value) > _MAX_ABSOLUTE_POSITION or abs(y_value) > _MAX_ABSOLUTE_POSITION:
        return None
    return (x_value, y_value)


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized:
        return None
    return normalized[:_MAX_TEXT_LENGTH]


def _bounded_int(value: Any, minimum: int, maximum: int) -> int | None:
    if not isinstance(value, int):
        return None
    if not minimum <= value <= maximum:
        return None
    return value


def _health(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    normalized = float(value)
    if not math.isfinite(normalized) or not 0 <= normalized <= 1000000.0:
        return None
    return normalized


def _finite_number(value: Any, maximum: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    normalized = float(value)
    if not math.isfinite(normalized) or normalized < 0.0 or normalized > maximum:
        return None
    return normalized


def _snapshot_combat(combat: Mapping[str, Any], now_ms: int) -> dict[str, Any]:
    """Return the JSON-safe combat feed values at snapshot time."""
    source = combat if isinstance(combat, Mapping) else {}
    in_combat: bool | None = None
    in_combat_value = source.get('in_combat')
    in_combat_ms = _safe_timestamp(source.get('in_combat_ms'))
    if isinstance(in_combat_value, bool) and in_combat_ms is not None and now_ms - in_combat_ms <= _IN_COMBAT_TTL_MS:
        in_combat = in_combat_value
    cooldowns: dict[str, int] = {}
    raw_cooldowns = source.get('cooldowns')
    if isinstance(raw_cooldowns, Mapping):
        for slot, ready_at in raw_cooldowns.items():
            if not isinstance(slot, int) or not isinstance(ready_at, int):
                continue
            remaining = ready_at - now_ms
            if remaining > 0:
                cooldowns[str(slot)] = remaining
    attackers: list[int] = []
    attacker_ages_ms: dict[str, int] = {}
    raw_attackers = source.get('attackers')
    if isinstance(raw_attackers, Mapping):
        for attacker_id, stamp in sorted(raw_attackers.items()):
            if not isinstance(attacker_id, int) or not isinstance(stamp, int):
                continue
            age_ms = now_ms - stamp
            if age_ms <= _ATTACKER_TTL_MS:
                attackers.append(attacker_id)
                attacker_ages_ms[str(attacker_id)] = max(0, age_ms)
    last_attacker = source.get('last_attacker_id')
    if not isinstance(last_attacker, int) or last_attacker not in attackers:
        last_attacker = attackers[-1] if attackers else None
    dead_ids: list[int] = []
    raw_dead = source.get('dead')
    if isinstance(raw_dead, Mapping):
        for entity_id, stamp in sorted(raw_dead.items()):
            if isinstance(entity_id, int) and isinstance(stamp, int) and now_ms - stamp <= _DEATH_TTL_MS:
                dead_ids.append(entity_id)
    casting = _combat_cast_record(source.get('casting'), now_ms)
    enemy_cast = _combat_cast_record(source.get('enemy_cast'), now_ms)
    stunned_until = source.get('stunned_until_ms')
    knocked_until = source.get('knocked_down_until_ms')
    cancelled_at = source.get('harvest_cancelled_ms')
    if not isinstance(cancelled_at, int) or now_ms - cancelled_at > _HARVEST_CANCEL_TTL_MS:
        cancelled_at = None
    last_cast = source.get('last_spell_cast')
    if isinstance(last_cast, Mapping) and now_ms - int(last_cast.get('at_ms') or 0) <= _CAST_TTL_MS:
        last_spell_cast: dict[str, Any] | None = {
            'casterId': last_cast.get('caster_id'),
            'spellId': last_cast.get('spell_id'),
            'targetId': last_cast.get('target_id'),
            'atMs': last_cast.get('at_ms'),
        }
    else:
        last_spell_cast = None
    energy = _finite_number(source.get('energy'), _MAX_ENERGY_VALUE)
    max_energy = _finite_number(source.get('max_energy'), _MAX_ENERGY_VALUE)
    return {
        'inCombat': in_combat,
        'energy': energy,
        'maxEnergy': max_energy if max_energy is not None and max_energy > 0 else None,
        'cooldowns': cooldowns,
        'casting': casting,
        'stunned': isinstance(stunned_until, int) and now_ms < stunned_until,
        'knockedDown': isinstance(knocked_until, int) and now_ms < knocked_until,
        'attackers': attackers,
        'attackerAgesMs': attacker_ages_ms,
        'lastAttackerId': last_attacker,
        'deadIds': dead_ids,
        'enemyCast': enemy_cast,
        'harvestCancelledAtMs': cancelled_at,
        'lastSpellCast': last_spell_cast,
    }


def _combat_cast_record(value: Any, now_ms: int) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    started_ms = value.get('started_ms')
    if not isinstance(started_ms, int) or now_ms - started_ms > _CAST_TTL_MS:
        return None
    return {
        'casterId': value.get('caster_id'),
        'spellId': value.get('spell_id'),
        'targetId': value.get('target_id'),
        'startedAtMs': started_ms,
        'dangerous': bool(value.get('dangerous')),
    }


def _equipment_values(value: Any) -> list[int] | None:
    if not isinstance(value, list) or len(value) > 32:
        return None
    values = [_bounded_int(item, 0, 10000000) for item in value]
    if not all(v is not None for v in values):
        return None
    return values  # type: ignore


def _catalog_image_stem(value: Any) -> str | None:
    if not isinstance(value, str) or _MOBILE_CATALOG_IMAGE_STEM.fullmatch(value) is None:
        return None
    return value


def _equipment_icon_values(value: Any) -> list[str | None] | None:
    if not isinstance(value, list) or len(value) > _MAX_EQUIPMENT_ICON_SLOTS:
        return None
    values: list[str | None] = []
    for item in value:
        if item is None:
            values.append(None)
            continue
        stem = _catalog_image_stem(item)
        if stem is None:
            return None
        values.append(stem)
    return values


def _guid_key(value: Any) -> str | None:
    payload = _strict_byte_array(value)
    if payload is None or len(payload) != 16 or not any(payload):
        return None
    return hashlib.sha256(bytes(payload)).hexdigest()


def _strict_byte_array(value: Any) -> list[int] | None:
    if isinstance(value, (bytes, bytearray)):
        payload = list(value)
    elif isinstance(value, dict) and set(value) == {'type', 'data'} and value.get('type') == 'Buffer' and isinstance(value.get('data'), list):
        payload = value.get('data')
    else:
        return None
    if len(payload) > _MAX_BUFFER_LENGTH or any(not isinstance(item, int) or not 0 <= item <= 255 for item in payload):
        return None
    return list(payload)


def _bounded_number_array(value: Any, *, maximum: int) -> list[int] | None:
    byte_payload = _strict_byte_array(value)
    if byte_payload is not None:
        return byte_payload
    if not isinstance(value, list) or len(value) > _MAX_ENTITIES:
        return None
    if not all(isinstance(item, int) and 0 <= item <= maximum for item in value):
        return None
    return list(value)


def _inspect_equipment_ids(value: Any) -> bool:
    if not isinstance(value, list) or len(value) != 10:
        return False
    return all(_entity_id(item) is not None for item in value)


def _item_power(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    normalized = float(value)
    if not math.isfinite(normalized) or not 0 <= normalized <= 10000.0:
        return None
    return normalized


def _bounded_entity(entity: Mapping[str, Any]) -> dict[str, Any] | None:
    entity_id = _entity_id(entity.get('id'))
    if 'x' in entity and 'y' in entity:
        position = _position_pair(entity.get('x'), entity.get('y'))
        if position is None:
            return None
        x, y = position
    else:
        x, y = None, None
    last_seen = _safe_timestamp(entity.get('last_seen_ms'))
    if entity_id is None or last_seen is None:
        return None
    result: dict[str, Any] = {'id': entity_id, 'last_seen_ms': last_seen}
    if x is not None and y is not None:
        result.update({'x': x, 'y': y})
    for key in ('label', 'type', 'guild'):
        text = _text(entity.get(key))
        if text is not None:
            result[key] = text
    icon = _catalog_image_stem(entity.get('icon'))
    if icon is not None:
        result['icon'] = icon
    for key, maximum in (('tier', 12), ('enchantment', 4), ('rarity', 10), ('amount', 1000000)):
        value = _bounded_int(entity.get(key), 0, maximum)
        if value is not None:
            result[key] = value
    health = _health(entity.get('health'))
    if health is not None:
        result['health'] = health
    max_health = _health(entity.get('max_health'))
    if max_health is not None:
        result['max_health'] = max_health
    item_power = _item_power(entity.get('item_power'))
    if item_power is not None:
        result['item_power'] = item_power
    if isinstance(entity.get('mounted'), bool):
        result['mounted'] = entity['mounted']
    equipment = _equipment_values(entity.get('equipment'))
    if equipment is not None:
        result['equipment'] = equipment
    equipment_icons = _equipment_icon_values(entity.get('equipment_icons'))
    if equipment_icons is not None:
        result['equipment_icons'] = equipment_icons
    kind = entity.get('kind')
    if kind in frozenset({'caged', 'fishing'}):
        result['kind'] = kind
    return result


def _snapshot_inventory(inventory: Mapping[int, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return the newest inventory pickups first, capped for the UI."""
    entries: list[dict[str, Any]] = []
    for item_id in inventory:
        entry = inventory[item_id]
        marker: dict[str, Any] = {'itemId': item_id, 'amount': int(entry.get('amount', 0))}
        name = entry.get('name')
        if isinstance(name, str) and name:
            marker['name'] = name
        last_at_ms = entry.get('last_at_ms')
        if isinstance(last_at_ms, int):
            marker['lastAtMs'] = last_at_ms
        entries.append(marker)
    entries.sort(key=lambda marker: marker.get('lastAtMs', 0), reverse=True)
    return entries[:_MAX_INVENTORY_ITEMS]


def _snapshot_bucket(bucket: Mapping[int, Mapping[str, Any]], kind: str) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for entity_id in sorted(bucket):
        entity = bucket[entity_id]
        if 'x' not in entity or 'y' not in entity:
            continue
        marker = {'id': entity['id'], 'kind': kind, 'x': entity['x'], 'y': entity['y']}
        for source, target in (('label', 'label'), ('type', 'type'), ('icon', 'icon'), ('guild', 'guild'), ('tier', 'tier'), ('enchantment', 'enchantment'), ('rarity', 'rarity'), ('health', 'health'), ('max_health', 'maxHealth'), ('item_power', 'itemPower'), ('mounted', 'mounted'), ('equipment', 'equipment'), ('equipment_icons', 'equipmentIcons'), ('amount', 'amount')):
            if source in entity:
                if source in ('equipment', 'equipment_icons'):
                    marker[target] = list(entity[source])
                else:
                    marker[target] = entity[source]
        marker['lastSeenMs'] = entity['last_seen_ms']
        markers.append(marker)
    return markers


def _snapshot_objects(bucket: Mapping[int, Mapping[str, Any]]) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for entity_id in sorted(bucket):
        entity = bucket[entity_id]
        marker = {'id': entity['id'], 'kind': entity['kind'], 'type': entity['type'], 'x': entity['x'], 'y': entity['y'], 'lastSeenMs': entity['last_seen_ms']}
        markers.append(marker)
    return markers


def _safe_timestamp(value: Any) -> int | None:
    if isinstance(value, int) and 0 <= value <= _MAX_ENTITY_ID:
        return value
    return None


def _safe_clock_value(clock: Callable[[], object]) -> int | None:
    try:
        return _safe_timestamp(clock())
    except Exception:
        return None


def _system_clock_ms() -> int:
    return int(time.time() * 1000)


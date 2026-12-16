# Event model

This page describes the small event layer: the event record, the bus, the
publication counters and the route tables that classify messages.

Files: `ass_radar/events.py`, `ass_radar/event_path_stats.py`,
`ass_radar/product_events.py`, `ass_radar/player_positions.py`.

## `RadarEvent`

`RadarEvent` is a frozen dataclass. A subscriber cannot change an event after it
is published, so no race can start from shared event data.

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `kind` | `str` | required | `event`, `request` or `response` in practice |
| `code` | `int` | required | The observed message or operation code |
| `parameters` | `dict[int or str, Any]` | `{}` | Photon parameter table |
| `source` | `str` | `"unknown"` | Free-form origin label |
| `raw` | `bytes or None` | `None` | Optional raw payload |
| `metadata` | `dict[str, Any]` | `{}` | Routing and position metadata |
| `runtime_source` | `RuntimeSource` | `UNKNOWN` | Normalised origin |

`__post_init__` normalises `runtime_source`. You can pass a string; an unknown
string becomes `RuntimeSource.UNKNOWN`.

```python
from ass_radar.events import RadarEvent, RuntimeSource

event = RadarEvent(
    kind="event",
    code=3,
    parameters={0: 77, 4: 12.5, 5: -8.0, 252: 3},
    metadata={"position_source": "local_relay_xor", "routed_code": 3},
    runtime_source="relay",
)
assert event.runtime_source is RuntimeSource.RELAY
```

### `RuntimeSource`

| Member | Value |
| --- | --- |
| `CAPTURE` | `"capture"` |
| `RELAY` | `"relay"` |
| `REPLAY` | `"replay"` |
| `UNKNOWN` | `"unknown"` |

`RuntimeSource.normalize(value)` returns the matching member, or `UNKNOWN` for
any other value. It accepts a member, a string or a value of another type.

## `Subscription`

`bus.subscribe(callback)` returns a `Subscription`.

| Method | Effect |
| --- | --- |
| `unsubscribe()` | Removes the callback once. A second call does nothing. |

A subscription keeps the callback and the bus. Use it in `finally` blocks so a
long-lived bus does not keep dead callbacks.

## `RadarEventBus`

| Member | Signature | Behaviour |
| --- | --- | --- |
| `__init__` | `(*, clock_ms: Callable[[], int] or None = None)` | Optional clock for the counters |
| `subscribe` | `(callback) -> Subscription` | Adds a callback under a lock |
| `unsubscribe` | `(callback) -> None` | Removes the exact callback object |
| `publish` | `(event) -> None` | Counts the event, then calls each callback |
| `event_path_stats` | property | The `EventPathStats` of this bus |
| `event_path_snapshot` | `() -> EventPathSnapshot` | Current counters |
| `reset_event_path_source` | `(source) -> int` | Zero one source, return the new revision |

Order and error rules:

- `publish` records the event first, then copies the subscriber list under the
  lock, then calls each callback outside the lock.
- A callback runs in the publishing thread.
- An exception in a callback stops the loop for that event. The bus has no
  error sink. Catch your own errors inside the callback.

```python
from ass_radar.events import RadarEvent, RadarEventBus

bus = RadarEventBus()

def on_event(event: RadarEvent) -> None:
    print(event.code)

subscription = bus.subscribe(on_event)
bus.publish(RadarEvent(kind="event", code=29))
print(bus.event_path_snapshot().total_published)   # 1
subscription.unsubscribe()
```

## `EventPathStats`

`EventPathStats` counts published events per runtime source. It is thread-safe
and uses an `RLock`.

| Member | Signature | Behaviour |
| --- | --- | --- |
| `__init__` | `(*, clock_ms=None)` | Default clock is wall time in ms |
| `record_published` | `(event) -> None` | Adds one count under the normalised source |
| `reset_source` | `(source) -> int` | Sets that source to 0, bumps the revision |
| `snapshot` | `() -> EventPathSnapshot` | Frozen copy of the counters |

`EventPathSnapshot` fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `revision` | `int` | Count of resets |
| `total_published` | `int` | Total events, never reset |
| `counts_by_source` | `dict[str, int]` | Count per source value |
| `last_published_ms` | `int or None` | Last publish time |
| `last_reset_source` | `str or None` | Last reset target |
| `last_reset_ms` | `int or None` | Last reset time |

A reset clears one source only. `total_published` keeps its value, so a reset is
not a full wipe.

## Route codes

Photon messages carry a code. Some transports put the real code in a parameter
instead:

- Events use parameter `252`.
- Requests and responses use parameter `253`.

`resolve_event_route` reads that parameter and returns a `RouteResolution`.

```python
from ass_radar.product_events import resolve_event_route

resolution = resolve_event_route(kind="event", observed_code=132, parameters={252: 3})
assert resolution.routed.code == 3
assert resolution.from_parameter is True
```

Resolution rules:

| Input | Result |
| --- | --- |
| Bad `kind` | `None` |
| `observed_code` not an `int` in 0..65535 | `None` |
| `parameters` not a mapping | `None` |
| No routing parameter | Resolution with `routed == observed`, `from_parameter=False` |
| Routing parameter is an `int` in 0..65535 | That code |
| Routing parameter is a decimal string | That code, with no leading zero and at most 5 digits |
| Both int and string forms present and different | `None` |
| Any other routing value | `None` |

`EventRoute` rejects a bad `kind` or `code` with `ValueError("invalid_event_route")`.
It is frozen, ordered and slotted, so routes work as set members and sort keys.

### Helper functions

| Function | Returns |
| --- | --- |
| `resolve_radar_event_route(event)` | Resolution for a `RadarEvent`, or `None` |
| `get_product_event_routes(name)` | A route set, or `ValueError("invalid_product_event_set")` |
| `event_parts_in_product_set(kind=, observed_code=, parameters=, event_set=)` | `bool` |
| `radar_event_in_product_set(event, event_set)` | `bool` |
| `is_valid_product_event_set(name)` | `bool` |

## Product route sets

Four named sets exist. `PRODUCT_EVENT_SET_NAMES` lists them in this order:

| Set | Purpose |
| --- | --- |
| `radar-core` | Messages the radar needs for markers and inventory |
| `dungeon-intel` | The small subset for dungeon and mists transitions |
| `relay` | `radar-core` plus the registry-only messages |
| `evidence` | A wider set used to check captures and fixtures |

### `radar-core`

| Kind | Codes |
| --- | --- |
| `event` | 1, 3, 6, 7, 26, 27, 29, 30, 32, 39, 40, 46, 47, 61, 90, 91, 123, 211, 325, 358, 361, 365, 393, 521, 532, 533 |
| `request` | 22, 143, 473 |
| `response` | 2, 41, 143 |

### `dungeon-intel`

| Kind | Codes |
| --- | --- |
| `request` | 473 |
| `response` | 2, 41 |
| `event` | 521 |

### `relay`

`radar-core` plus the registry-only routes:

| Kind | Codes |
| --- | --- |
| `event` | 285, 395, 520, 522, 523, 525, 531, 558, 560, 620 |

### `evidence`

| Kind | Codes |
| --- | --- |
| `event` | 1, 3, 6, 11, 29, 39, 40, 46, 59, 61, 90, 123, 285, 323, 325, 391, 393, 518, 519, 520, 521, 529, 530, 531, 532, 556, 558, 598, 600, 602 |
| `request` | 21, 22 |
| `response` | 2, 35, 41, 137 |

### Special sets

| Set | Members | Use |
| --- | --- | --- |
| `POSITION_SENSITIVE_ROUTES` | event 3 | Routes whose position needs the XOR key |
| `DIAGNOSTIC_ONLY_ROUTES` | events 600 and 602 | Key-sync messages: state only, never a marker |
| `FIXTURE_SENSITIVE_ROUTES` | events 598, 600, 602 | Routes that must not appear in a public capture |

### Invariants checked at import

The module raises `RuntimeError("invalid_product_event_policy")` at import when
a rule breaks:

- `dungeon-intel` is a subset of `radar-core`.
- `radar-core` is a subset of `relay`.
- The registry-only routes do not overlap `radar-core`.
- Diagnostic-only routes are in `evidence`.
- Diagnostic-only routes do not overlap `relay`.
- Diagnostic-only routes are inside the fixture-sensitive set, which is inside
  `evidence`.

These checks fail fast if a code is added to the wrong table.

## Named event codes

`product_events` gives names to the codes that the code uses. The full list is in
[api.md](api.md). The most used ones:

| Name | Code | Meaning |
| --- | --- | --- |
| `EVENT_LEAVE` | 1 | An entity left |
| `EVENT_MOVE` | 3 | An entity moved |
| `EVENT_HEALTH_UPDATE` | 6 | A health value |
| `EVENT_HEALTH_UPDATES` | 7 | Health values for an entity |
| `EVENT_INVENTORY_PUT_ITEM` | 26 | An item object sits in a slot |
| `EVENT_INVENTORY_DELETE_ITEM` | 27 | An item object left |
| `EVENT_NEW_CHARACTER` | 29 | A player spawned |
| `EVENT_NEW_SIMPLE_ITEM` | 32 | A new item stack |
| `EVENT_NEW_HARVESTABLE_OBJECT_LIST` | 39 | A resource batch |
| `EVENT_NEW_HARVESTABLE_OBJECT` | 40 | One resource |
| `EVENT_HARVESTABLE_CHANGE_STATE` | 46 | Resource charges changed |
| `EVENT_NEW_MOB` | 123 | A mob appeared |
| `EVENT_MOUNTED` | 211 | Mount state |
| `EVENT_NEW_LOOT_CHEST` | 393 | A chest |
| `OP_JOIN` | 2 | Join response |
| `OP_MOVE` | 22 | Move request |
| `OP_CHANGE_CLUSTER` | 41 | Zone change response |
| `OP_GET_CHARACTER_EQUIPMENT` | 143 | Equipment request and response |

## Position trust

`ass_radar/player_positions.py` answers two questions.

| Function | True when |
| --- | --- |
| `is_trusted_player_position_source(value)` | A string in `local_relay_xor`, `local_relay_decrypted`, `vps_relay_xor`, `vps_relay_decrypted` |
| `is_trusted_player_spawn_position_source(value)` | A string in `vps_relay_xor`, `local_relay_xor` |
| `is_plausible_player_position(x, y)` | Both are `int` or `float` (not `bool`), finite, and at most 100000 in absolute value |

`MAX_ABSOLUTE_PLAYER_POSITION = 100000.0`.

Numbers are converted with `float()` inside a `try`, so an object that raises
`OverflowError` or `TypeError` gives `False`, not an exception.

## Tests

- `tests/test_settings.py` and the GUI tests use the bus only indirectly.
- Route resolution and position trust are exercised through the bridge and the
  mobile router.
- The invariants run at import, so any test that imports `product_events`
  checks them.

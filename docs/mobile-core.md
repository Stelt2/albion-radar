# Mobile state and snapshots

`ass_radar/mobile_core.py` is the platform-neutral model. It turns decoded
events into markers, bounds every value, expires stale data, and exports one
JSON document. The GUI, a phone app and the console all read that document.

## Three classes

| Class | Job |
| --- | --- |
| `MobileRadarState` | Holds the zone, local player, five marker buckets and inventory |
| `MobileDomainRouter` | Maps a routed code to a small handler; returns `True` on change |
| `AndroidPhotonAdapter` | Owns one processor per flow, feeds the router, emits snapshots |

Support types: `MobileCatalog` (validated lookup data) and the snapshot helpers.

## `MobileRadarState`

| Field | Type | Default |
| --- | --- | --- |
| `clock_ms` | `Callable[[], int]` | wall time in ms |
| `revision` | `int` | 0 |
| `zone_session_id` | `int` | 0 |
| `map_id` | `str or None` | `None` |
| `zone_name` | `str` | `""` |
| `map_asset` | `str or None` | `None` |
| `bounds` | `dict[str, float]` | `{minX: 0, minY: 0, maxX: 1, maxY: 1}` |
| `local_player_id` | `int or None` | `None` |
| `local_player` | `dict` | `{x: 0.0, y: 0.0}` |
| `players` | `dict[int, dict]` | `{}` |
| `resources` | `dict[int, dict]` | `{}` |
| `mobs` | `dict[int, dict]` | `{}` |
| `chests` | `dict[int, dict]` | `{}` |
| `objects` | `dict[int, dict]` | `{}` |
| `inventory` | `dict[int, dict]` | `{}` |

`snapshot()` copies the local player, then adds two derived values:

- `mounted`: kept on the local player from the mount event (code 211). When it
  is not set there, it is copied from the `players` entry with the same id, when
  it is a bool.
- `underAttack`: true when `lastDamagedMs` exists and the age is at most 3000 ms.
  An old timestamp becomes `False` at snapshot time.

## Router dispatch table

`dispatch(event)` normalises the parameters, resolves the code, and calls one
handler. `revision` increments only when a handler reports a change.

### Responses

| Code | Handler | Effect |
| --- | --- | --- |
| 2 | `_join` | Set map, local player id, local position |
| 41 | `_transition` | Change zone |
| 143 | `_equipment_response` | Add item power after an inspect request |
| other | none | Ignored |

### Requests

| Code | Handler | Effect |
| --- | --- | --- |
| 22 | `_set_local_position` | Set local x/y from parameter 1 |
| 143 | `_equipment_request` | Remember a pending inspect, bound to a guid and zone session |
| other | none | Ignored |

### Events

| Code | Handler | Effect |
| --- | --- | --- |
| 1 | `_remove_everywhere` | Remove the id from every bucket |
| 3 | `_move` | Move a known marker; add a player when the source is trusted and the position plausible |
| 6, 7, 91 | `_health` | Health, max health, local damage detection |
| 29 | `_player_spawn` | Add or update a player, guild, equipment, icons, spawn position |
| 30, 32 | `_new_item` | Add the growth of an item stack to inventory totals |
| 26 | `_inventory_put` | Remember the item in a slot |
| 27 | `_inventory_delete` | Forget an item object |
| 90 | `_equipment` | Update equipment and icons |
| 211 | `_mounted` | Mount flag from parameter 11, on the players entry and on the local player |
| 39 | `_resource_list` | Batch of resources, either column arrays or a list of dicts |
| 40 | `_resource` | One resource |
| 46 | `_resource_state` | Charges changed; 0 removes the node |
| 123 | `_mob` | Add or update a mob, type, label, health, icon |
| 47 | `_touch_bucket` | Refresh the mob's last-seen time |
| 361 | `_object` | Fishing object |
| 358 | `_remove_object_kind` | Remove a fishing object |
| 393 | `_chest` | Chest with position, type and rarity |
| 532 | `_object` | Caged object |
| 533 | `_remove_object_kind` | Remove a caged object |
| 8 | `_energy` | Local energy and maximum energy |
| 14 | `_cast_start` | Local cast, or an enemy cast for the interrupt rule |
| 18 | `_cast_finished` | Clear the active cast |
| 19 | `_cast_spell` | Remember the last spell cast |
| 60 | `_harvest_cancel` | HarvestCancel timestamp |
| 164 | `_died` | Remove the dead id from mobs and players, record it in `deadIds` |
| 165, 166 | `_disabled` | Local player stunned or knocked down |
| 249 | `_spell_cooldown` | Spell slot cooldown in seconds |
| 277 | `_in_combat` | InCombatStateUpdate flag |
| other | none | Ignored |

Event parameters can use int or decimal-string keys. `_normalize_parameters`
converts numeric strings and rejects a table with two different values for the
same number.

### Zone change

`_set_zone(map_id)`:

1. Stop when the map is the same.
2. Set `map_id`, `zone_name`, `map_asset` and `bounds` from the catalog, or use
   `map_id` as the name and the fallback bounds `(-412.5, -412.5, 412.5, 412.5)`.
3. Increment `zone_session_id`.
4. Clear the local player id and keep only x and y.
5. Clear all five buckets, the guid map and the pending equipment request.

## Damage and combat state

`_update_local_health` is careful on purpose:

- A health update from code 6 or 7 that lowers the value sets
  `lastDamagedMs` and `underAttack = True`.
- Code 91 (regeneration) never starts combat.
- A lower value from a non-damage event is ignored, so a reused value cannot
  fake damage.
- `underAttack` clears after 3000 ms without a new drop.

Only a drop in health starts a fight. Regeneration and a rising value never do.

## Inventory accounting

The inventory is a map of `item_id` to `{item_id, amount, name, last_at_ms}`.

- Event 30 or 32 sends the new stack total for an item object. The router keeps
  the last total per object and adds only the difference.
- The first 2000 ms after the relay starts is the baseline. The inventory the
  player already had is not counted as gathered.
- A zone change repeats a known stack with a new object id. A total equal to the
  known total is not counted.
- Event 26 remembers the slot, but only adds one unit when the object is
  unknown. Slot 0 may arrive as a missing parameter.
- The list is capped at 64 items and 512 slots. The least recently seen item is
  dropped first.
- Names come from the catalog item list, when the catalog supplies one. Without
  a catalog, the name is `None`.

## TTLs and limits

| Name | Value | Applies to |
| --- | --- | --- |
| `_MAX_ENTITIES` | 512 | Each bucket |
| `_MAX_TEXT_LENGTH` | 128 | Labels, guilds, types, ids |
| `_MAX_ENTITY_ID` | 9007199254740991 | Ids and timestamps |
| `_MAX_ABSOLUTE_POSITION` | 100000 | x and y |
| `_PLAYER_MOB_NEAR_TTL_MS` | 300000 | Quiet player or mob within 80 units |
| `_PLAYER_MOB_FAR_TTL_MS` | 5000 | Quiet player or mob farther away |
| `_PLAYER_MOB_NEAR_DISTANCE` | 80.0 | Near threshold in world units |
| `_OBJECT_TTL_MS` | 40000 | Chests and objects |
| `_RESOURCE_TTL_MS` | 180000 | Resources |
| `_EQUIPMENT_RESPONSE_TTL_MS` | 5000 | Pending inspect |
| `_UNDER_ATTACK_TTL_MS` | 3000 | Combat flag |
| `_ITEM_BASELINE_MS` | 2000 | Inventory baseline |
| `_MAX_INVENTORY_ITEMS` | 64 | Inventory entries |
| `_MAX_INVENTORY_SLOTS` | 512 | Slot map |
| `_MAX_PENDING_ITEMS` | 256 | Item object map |
| `_MAX_ITEM_ID` | 1000000 | Item id |
| `_MAX_ITEM_AMOUNT` | 1000000 | Amount |
| `_MAX_BUFFER_LENGTH` | 512 | Byte arrays |
| `_MAX_MOBILE_FLOWS` | 512 | Open flows in one adapter |
| `_MAX_MOBILE_PAYLOAD_BYTES` | 65536 | One payload |
| `_MAX_MOBILE_CATALOG_BYTES` | 524288 | Catalog JSON |
| `_MAX_MOBILE_CATALOG_MAPS` | 1024 | Catalog map entries |
| `_MAX_MOBILE_MOB_AVATARS` | 16384 | Mob avatar list |
| `_MAX_MOBILE_ITEM_ICONS` | 65536 | Item icon list |
| `_MAX_EQUIPMENT_ICON_SLOTS` | 9 | Equipment icons |
| `_MAX_CLEANUP_INTERVAL_MS` | 60000 | Cleanup interval bound |

Why the player and mob TTLs differ: the game sends a move event only when an
entity moves. A player or mob that stands still next to you is still there, so
the marker stays for 5 minutes. A quiet marker far away has a stale position, so
it is dropped after 5 seconds. A remove event or a mob at 0 health removes the
marker at once.

## Cleanup

`cleanup(now_ms=None)` does four things and returns whether anything changed:

1. Clear `underAttack` when it is older than 3000 ms.
2. Drop players and mobs past their near or far TTL.
3. Drop chests and objects after 40 s and resources after 180 s.
4. Prune guid keys and a pending equipment request whose player is gone.

`AndroidPhotonAdapter` calls cleanup at most every `cleanup_interval_ms`
(default 1000, allowed 1..60000).

## Snapshot schema `marker_snapshot_v1`

```json
{
  "schema": "marker_snapshot_v1",
  "revision": 118,
  "capturedAtMs": 1733900000000,
  "zone": {
    "mapId": "1000", "name": "Lymhurst", "sessionId": 3,
    "mapAsset": "maps/1000.webp",
    "bounds": {"minX": -305.0, "minY": -305.0, "maxX": 295.0, "maxY": 295.0}
  },
  "localPlayer": {"id": 501, "x": 12.0, "y": -30.5, "health": 1180.0,
                   "maxHealth": 1200.0, "mounted": false, "underAttack": true},
  "players": [...],
  "resources": [...],
  "mobs": [...],
  "chests": [...],
  "objects": [...],
  "inventory": [...],
  "combat": {"inCombat": true, "energy": 80.0, "maxEnergy": 100.0,
             "cooldowns": {"0": 4200}, "casting": null, "enemyCast": null,
             "stunned": false, "knockedDown": false,
             "attackers": [41], "lastAttackerId": 41, "deadIds": [],
             "harvestCancelledAtMs": null, "lastSpellCast": null}
}
```

### `combat`

The `combat` object holds the feed values the auto defense rule reads. Each
value expires at snapshot time, so a lost end event cannot pin the bot.

| Key | Type | Meaning |
| --- | --- | --- |
| `inCombat` | bool or null | Event 277 flag, valid for 60 s |
| `energy`, `maxEnergy` | float or null | Event 8 values |
| `cooldowns` | dict slot to ms remaining | Event 249, only slots still on cooldown |
| `casting` | dict or null | Local cast from event 14, cleared by 18, 6 s limit |
| `enemyCast` | dict or null | Enemy cast with `casterId`, `spellId`, `targetId`, `dangerous` |
| `stunned`, `knockedDown` | bool | Events 165 and 166, default 2.5 s and 3 s when no duration |
| `attackers` | list[int] | Mobs or players that damaged you in the last 3 s |
| `attackerAgesMs` | dict id to ms | Age of the last hit from each attacker in `attackers` |
| `lastAttackerId` | int or null | The last id that damaged you |
| `deadIds` | list[int] | Event 164 ids, kept for 15 s |
| `harvestCancelledAtMs` | int or null | Event 60 timestamp, kept for 5 s |
| `lastSpellCast` | dict or null | Event 19 caster, spell and target |

### `localPlayer`

| Key | Type | Present when |
| --- | --- | --- |
| `x`, `y` | float | Always |
| `id` | int | After a join |
| `mounted` | bool | A mount event or the player bucket knows it |
| `health`, `maxHealth` | float | Known |
| `lastDamagedMs` | int | A damage drop happened |
| `underAttack` | bool | A damage drop exists, computed at snapshot time |

### Marker buckets

`players`, `resources`, `mobs`, `chests` share one shape. Markers are sorted by
id, and a marker with no position is left out.

| Key | Type | Present when |
| --- | --- | --- |
| `id` | int | Always |
| `kind` | str | Always: `player`, `resource`, `mob`, `chest` |
| `x`, `y` | float | Always |
| `lastSeenMs` | int | Always |
| `label` | str | Known |
| `type` | str | Resource family, `mob:<id>`, or chest label |
| `icon` | str | Catalog image stem |
| `guild` | str | Players |
| `tier` | int 0..12 | Resources, some mobs |
| `enchantment` | int 0..4 | Resources, mobs |
| `rarity` | int 0..10 | Chests |
| `health`, `maxHealth` | float | Players and mobs |
| `itemPower` | float | Inspected players |
| `mounted` | bool | Players |
| `equipment` | list[int] | Players |
| `equipmentIcons` | list of str or null | Players |
| `amount` | int | Resource charges |

`objects` has `id`, `kind` (`caged` or `fishing`), `type`, `x`, `y`,
`lastSeenMs`.

`inventory` is a list of `{itemId, amount, name?, lastAtMs?}`, newest first,
capped at 64.

### Bounding rules

Before a marker is stored, `_bounded_entity` checks it:

| Field | Rule |
| --- | --- |
| `id` | Int in 0..2^53-1, or a decimal string |
| `x`, `y` | Both present or both absent; finite; at most 100000 |
| `last_seen_ms` | Int in 0..2^53-1 |
| Text | Trimmed, at most 128 characters |
| `tier` | 0..12 |
| `enchantment` | 0..4 |
| `rarity` | 0..10 |
| `amount` | 0..1000000 |
| `health`, `max_health` | 0..1000000 |
| `item_power` | 0..10000 |
| `equipment` | At most 32 ints |
| `equipment_icons` | At most 9 stems or nulls |

A marker that fails the check is not stored. When a bucket is full, a new id
larger than the largest stored id is rejected instead of evicting a marker.

## Catalog schema `phone_radar_catalog_v2`

The catalog gives zone names, bounds, mob avatars and item icons. It is optional.
Pass `--catalog path.json` to the relay.

Top-level keys must be exactly these nine:

`maps`, `schema`, `itemIcons`, `mobAvatars`, `markerStyles`, `resourceTypes`,
`resourceFamilies`, `resourceTiers`, `resourceEnchantments`.

Fixed values:

| Key | Required value |
| --- | --- |
| `schema` | `"phone_radar_catalog_v2"` |
| `markerStyles` | `{"caged": "cage", "chest:blue": "blue", "chest:green": "green", "chest:legendary": "legendary", "chest:rare": "rare", "fishing": "fish", "localPlayer": "local-player-glyph", "mob": "mob-glyph", "player": "player-glyph"}` |
| `resourceFamilies` | `["fiber", "hide", "log", "ore", "rock"]` |
| `resourceTiers` | `[1, 8]` |
| `resourceEnchantments` | `[0, 4]` |
| `resourceTypes` | `[{"family": f, "first": a, "last": b}]` for `(0,5,log)`, `(6,10,rock)`, `(11,15,fiber)`, `(16,22,hide)`, `(23,27,ore)` |

Variable parts:

| Key | Rule |
| --- | --- |
| `maps` | Non-empty list, at most 1024; each entry has exactly `name`, `asset`, `mapId`, `bounds` |
| `maps[].mapId` | 1..128 characters, unique, strictly ascending |
| `maps[].name` | 1..128 characters |
| `maps[].asset` | `null` or `maps/<name>.webp`, at most 160 characters |
| `maps[].bounds` | `[minX, minY, maxX, maxY]`, finite, min below max, at most 100000 |
| `mobAvatars` | At most 16384 entries; `null` or a stem matching `^[A-Za-z0-9][A-Za-z0-9_@-]{0,127}$` |
| `itemIcons` | At most 65536 entries with the same stem rule |

The parser rejects duplicate keys, `NaN` and `Infinity`. Every failure raises a
`ValueError` whose message starts `invalid mobile catalog`.

The mob icon is chosen by `type_id - 16`, so a mob type of 20 uses
`mobAvatars[4]` when that entry exists.

## `AndroidPhotonAdapter`

```python
AndroidPhotonAdapter(
    processor_factory=RelayPhotonProcessor,
    *, clock_ms=None, catalog_json=None,
    cleanup_interval_ms=1000, event_hook=None,
)
```

| Method | Behaviour |
| --- | --- |
| `open_flow(flow_id)` | Adds a processor. A duplicate id or more than 512 flows raises `ValueError` |
| `process(flow_id, direction, payload)` | Returns `{"payloads": list[bytes], "snapshot": str or None}` |
| `close_flow(flow_id)` | Finalizes and drops the flow; returns `False` when it is unknown |

Rules in `process`:

- `flow_id` must be a non-empty string of at most 128 characters.
- `direction` must be `client_to_upstream` or `upstream_to_client`.
- `payload` must be `bytes` or `bytearray` and at most 65536 bytes.
- A processor error finalizes the flow and re-raises.
- The processor must return a list of `bytes`, or `TypeError` is raised.
- Cleanup runs at most once per interval.
- The snapshot is emitted only when the revision advanced. It is compact JSON
  with sorted keys and `allow_nan=False`.

The `event_hook` receives each raw event dict before routing. Its exceptions are
swallowed. Diagnostics are dropped on purpose, because they can hold transport
state.

`delay` note: the adapter never blocks on the network. It is a pure function of
its inputs plus the clock, which makes tests deterministic.

## Example

```python
import json
from ass_radar.mobile_core import AndroidPhotonAdapter

clock = [1_000_000]
adapter = AndroidPhotonAdapter(clock_ms=lambda: clock[0])
adapter.open_flow("phone")

result = adapter.process(
    "phone",
    "upstream_to_client",
    b"",  # a real Photon datagram here
)
for payload in result["payloads"]:
    send_to_client(payload)
if result["snapshot"]:
    print(json.loads(result["snapshot"])["revision"])

adapter.close_flow("phone")
```

## Tests

- `tests/test_gather_flow.py` and `tests/test_player_alert.py` feed snapshots
  with this schema.
- `tests/test_combat_casting.py` uses `localPlayer.underAttack`.
- No test opens the adapter with real packets. The router is checked through
  the snapshot dictionaries the GUI tests build.

## Related reading

- [gui.md](gui.md): how the window reads a snapshot.
- [configuration.md](configuration.md): the catalog and mask paths.
- [photon.md](photon.md): where the events come from.

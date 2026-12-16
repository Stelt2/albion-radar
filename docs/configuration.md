# Configuration and file paths

All settings live in two places: command line options and one JSON file. This
page lists every option, every saved key, every path the program reads and every
default.

## Command line

Entry point:

```bash
python -m ass_radar.relay.udp_proxy [options]
```

| Option | Values | Default | Notes |
| --- | --- | --- | --- |
| `--upstream-host` | host or IP | none | Required unless `--transparent`. `auto` means learn per client |
| `--upstream-port` | 1 to 65535 | `5056` | Server port |
| `--listen-host` | address | `0.0.0.0` | Bind address |
| `--listen-port` | 1 to 65535 | `5056` | Local port |
| `--idle-timeout` | positive float | `120.0` | Seconds |
| `--transparent` | flag | off | Windows and Administrator only |
| `--output` | `human`, `snapshot`, `raw` | `human` | `raw` cannot be used with `--gui` |
| `--catalog` | file path | none | `phone_radar_catalog_v2` JSON |
| `--verbose` | flag | off | Per-packet logs |
| `--item-log` | optional path | `item_events.log` when bare | At most 2000 lines |
| `--gui` | flag | off | Opens the window |
| `--mask` | file or folder | none | A* height mask |
| `--game-path` | file or folder | none | Game program for **Start game** |

Examples:

```bash
# Plain forward
python -m ass_radar.relay.udp_proxy --upstream-host 203.0.113.10

# Other ports and JSON output
python -m ass_radar.relay.udp_proxy --upstream-host 203.0.113.10 \
  --listen-port 6056 --upstream-port 6056 --output snapshot

# Window, catalog, mask folder, game path
python -m ass_radar.relay.udp_proxy --upstream-host 203.0.113.10 --gui \
  --catalog catalog.json --mask ./Masks --game-path "C:/Games/AlbionOnline"

# Transparent, follow the client
python -m ass_radar.relay.udp_proxy --transparent
```

Second desktop check:

```bash
python -m ass_radar.relay.second_desktop [--json]
```

Exit code 0 means the setup is ready. Exit code 1 means something is missing.

## Settings file

Path: `~/.ass_radar/settings.json`. On Windows that is
`C:\Users\<name>\.ass_radar\settings.json`.

`settings.load_settings()` returns `{}` when the file is missing, unreadable or
not a JSON object. `settings.save_settings(values)` creates the folder, writes a
temporary file and replaces the target, so a crash cannot leave a half file. It
returns `False` on a file error.

| Key | Type | Range or values | Set by |
| --- | --- | --- | --- |
| `show_map_background` | bool | | LAYERS |
| `show_height_mask` | bool | | LAYERS |
| `show_labels` | bool | | LAYERS |
| `show_players` | bool | | LAYERS |
| `show_mobs` | bool | | LAYERS |
| `show_resources` | bool | | LAYERS |
| `show_chests` | bool | | LAYERS |
| `show_objects` | bool | | LAYERS |
| `path_to_resource` | bool | | RESOURCE FILTER |
| `require_mount_to_walk` | bool | default `true` | AUTO MOVE (SETTINGS) |
| `avoid_mobs` | bool | default `false` | AUTO MOVE (SETTINGS) |
| `combat_casting` | bool | | COMBAT |
| `dismount_ability` | bool | default `false` | COMBAT, DISMOUNT ABILITY |
| `dismount_cooldown` | float | 0 to 30, default 5 | COMBAT, DISMOUNT ABILITY |
| `ability_cooldown` | float | 0 to 120, default 0 | COMBAT, DISMOUNT ABILITY |
| `auto_defense` | bool | default `false` | COMBAT, AUTO DEFENSE |
| `retreat_health_percent` | int | 5 to 90, default 30 | COMBAT, AUTO DEFENSE |
| `heal_potion_button` | str | `off`, `dpad_up`, `dpad_down`, `a`, `b`, `x`, `y`, `left_thumb`; default `off` | COMBAT, AUTO DEFENSE |
| `interrupt_spell` | str | `off`, `spell_1`, `spell_2`, `spell_3`; default `spell_3` | COMBAT, AUTO DEFENSE |
| `player_alert` | bool | | ALERTS |
| `player_alert_range` | float | 5 to 500, default 60 | ALERTS |
| `resource_filter` | str | `all`, `fiber`, `hide`, `log`, `ore`, `rock` | RESOURCE FILTER |
| `prefer_higher_tier` | bool | default `false` | RESOURCE FILTER (rail) |
| `min_node_amount` | int | 0 to 50, default 4 | RESOURCE FILTER (SETTINGS) |
| `tiers` | dict[str, list[int]] | type to T2..T8 | TIERS |
| `display_tiers` | dict[str, list[int]] | type to T2..T8 | RADAR FILTER |
| `zoom` | float | 0.1 to 6.0 | Zoom slider |
| `height_padding` | int | 0 to 8 | Heightmap pad |
| `spells` | dict[str, dict] | per spell name | COMBAT |
| `overlay` | dict | see below | OVERLAY |
| `market_watch` | bool | default `false` | MARKET, LOG |
| `market_tier` | str | `All` or `4` to `8`, default `All` | MARKET |
| `market_enchant` | str | `All` or `0` to `3`, default `All` | MARKET |
| `market_quality` | str | `All` or `1` to `5`, default `All` | MARKET |
| `market_buy_cities` | dict[str, bool] | buy city to ticked, default all | MARKET |
| `market_sell_cities` | dict[str, bool] | sell city to ticked, default all | MARKET |
| `market_setup_fee` | bool | default `false`; adds the 2.5% sell-order fee | MARKET |
| `market_max_age` | int | 1 to 10080, default 1440 | MARKET |
| `market_auto_refresh` | bool | default `true` | MARKET |
| `market_tax` | int | 4 to 8, default 8 | MARKET |
| `market_min_profit` | int | -10000000 to 10000000, default -10000000 | MARKET |
| `market_premium` | bool | default `false`; sets the tax to 4 | MARKET |
| `phone_panel` | bool | default `false` | SETTINGS, PHONE PANEL |
| `panel_pin` | str | 4 digits, empty when unset | SETTINGS, PHONE PANEL |
| `rail_blocks` | dict[str, bool] | block key to open state | Rail block headings |

Each spell object:

| Key | Type | Range | Default |
| --- | --- | --- | --- |
| `enabled` | bool | | `True` |
| `cooldown` | float | 0 to 300 | 8.0, 12.0, 15.0 |
| `cast_time` | float | 0 to 10 | 0.0 |
| `confirm` | bool | | `False` |

Each overlay object:

| Key | Type | Range | Default |
| --- | --- | --- | --- |
| `enabled` | bool | | `False` |
| `size` | str | `small`, `medium`, `large` | `medium` |
| `opacity` | int | 30 to 100 | 85 |
| `x` | int or null | any screen pixel | `null` |
| `y` | int or null | any screen pixel | `null` |

`phone_panel` starts the phone page on port 8765 when it is `true`. It needs a
`panel_pin` of exactly 4 digits; with any other value the switch turns itself
off and the page does not start. The page hides its controls behind that PIN
and keeps a cookie after the first correct try. Three wrong tries block that
phone for 30 seconds.

Bad values are ignored or clamped, not trusted. For example a zoom of 100 loads
as 6.0 and a range of 1 loads as 5.0. An overlay opacity of 5 loads as 30 and an
overlay size of `huge` loads as `medium`. A missing `spells` key keeps
`DEFAULT_ROTATION`.

`prefer_higher_tier` is the **Prefer higher tier** switch in the RADAR block.
With `true`, the pick takes the highest tier of the type that `node_order` puts
first, then the nearest node inside that tier. The type order still wins over
the tier, and a tier that is not ticked is never picked. With `false`, or with
any value that is not `true`, the pick takes the nearest allowed node as before.

Why this shape: the file is small, human-readable and safe to delete. Deleting
it resets the window to the defaults.

## Files read at runtime

| Path | Read by | Required |
| --- | --- | --- |
| `zones.json` or `zones.js` in the repo root | `map_alignment.parse_zones_file` | No; an empty map is used |
| `Maps/` or `maps/` | `MapAssetCache` | No; no background is drawn |
| `Masks/` or `masks/` | `MapAssetCache` | No |
| `mask.png` in the repo root | Mask fallback | No |
| `<zone>_height.png` beside the map | Mask lookup | No |
| `item_names.txt` beside `zones.json` | `gui._load_item_names` | No; names show as ids |
| `~/.ass_radar/settings.json` | `load_settings` | No |
| `~/.ass_radar/market_prices.json` | `MarketFeed.load` | No; records older than 7 days are dropped |
| A catalog JSON via `--catalog` | `_parse_mobile_catalog` | No |
| A mask via `--mask` | `MapAlignmentManager` | No |

`find_project_root` looks for `zones.json`, `zones.js`, `Maps/` or `maps/` in
this order: the start folder, the current working folder, then two levels above
the module file. It returns the module root when nothing matches.

## Files written at runtime

| Path | Written by | Notes |
| --- | --- | --- |
| `~/.ass_radar/settings.json` | GUI | Atomic replace |
| `item_events.log` or the `--item-log` path | Relay | Append, one JSON line per event |
| `~/.ass_radar/logs/market-dump.log` | Market watch | Append, one line per message, at most 20 MB |
| `~/.ass_radar/logs/market-dump-<timestamp>.log` | **Save market dump** | One copy of the detail lines |
| `~/.ass_radar/market_prices.json` | Market feed | Rewritten when the watch turns off |
| Nothing else | | No database, cache or log folder |

## Data files and their sizes

| File | Size | Format |
| --- | --- | --- |
| `zones.json` | 1423 entries, about 253 KB | Object keyed by zone id |
| `item_names.txt` | 12255 lines | Tab-separated `id<TAB>NAME`, CRLF |
| `Maps/*.webp` | 856 files | Map images |
| `Maps/*_height.png` | 434 files | Walkability masks |
| `python-manifest.json` | 323+ characters of JSON | Path, SHA-256 and size per source file |

`python-manifest.json` is a generated inventory of the package files. It is not
read by the code.

## Environment variables

| Variable | Used by | Purpose |
| --- | --- | --- |
| `PROGRAMFILES(X86)` | `game_launcher` | Install roots |
| `PROGRAMFILES` | `game_launcher` | Install roots |
| `HOME` or `USERPROFILE` | `Path.home()` | Settings folder |

No other environment variable changes behaviour. There is no `ASS_RADAR_*`
variable.

## Network defaults

| Item | Value |
| --- | --- |
| Game UDP port | 5056 |
| Relay listen port | 5056 |
| Phone panel port | 8765, all interfaces, only while `phone_panel` is on |
| Idle session timeout | 120 s |
| Loopback alias for the second desktop | `127.0.0.2` |
| Remote desktop size | 1920x1080 |

## Limits quick table

| Limit | Value | Where |
| --- | --- | --- |
| Datagram payload, mobile API | 65536 bytes | `mobile_core` |
| Catalog JSON | 524288 bytes | `mobile_core` |
| Photon message | 1048576 bytes | `photon.deserializer`, `photon.packet` |
| Decode values | 4096 | `PhotonDecodeLimits` |
| Decode depth | 64 | `PhotonDecodeLimits` |
| Array size | 65536 | `deserializer` |
| Fragments per message | 4096 | `photon.packet` |
| Pending segments | 64 | `photon.packet` |
| Pending segment bytes | 16 MiB | `photon.packet` |
| Open flows | 512 | `mobile_core` |
| Entities per bucket | 512 | `mobile_core` |
| Inventory items | 64 | `mobile_core` |
| Inventory slots | 512 | `mobile_core` |
| Item log lines | 2000 | `udp_proxy` |

## Ports and firewalls

- The relay binds `0.0.0.0:5056` by default. Windows Firewall may ask once.
  Allow the Python interpreter on the private network.
- If another program holds 5056, use `--listen-port` and point the client there.
- Transparent mode needs no client change, but it needs to see the real
  destination port. A server on a different port needs `--upstream-port`.

## Related reading

- [relay.md](relay.md): option behaviour and session lifecycle.
- [gui.md](gui.md): what each saved key controls.
- [appendix.md](appendix.md): the data files in detail.

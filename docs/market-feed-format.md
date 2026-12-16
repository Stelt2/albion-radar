# Market feed format (live debug log)

Source: `~/.ass_radar/logs/run.log`, tag `market`, written by
`MarketWatch.observe` in `ass_radar/mobile_core.py` through
`ass_radar/relay/run_log.py`.

Sample: 2026-12-12 20:32:50 to 20:39:33, 1958 `market` lines from one market
session with several page flips. This file describes what those lines hold.

## Line grammar

```
<time> | market | code <code>, <n> bytes, readable: <summary>
<time> | market | code <code>, <n> params, readable: <summary>
<time> | market | code <code>, <n> bytes, unreadable
```

## Fields

| Field | Example | Meaning |
| --- | --- | --- |
| time | `2026-12-12 20:39:22` | Local time of the event, one-second step |
| tag | `market` | Fixed. It is the only tag in the sample |
| code | `code 1` | Event code, or response/request operation code. The line does not say which |
| size | `14 bytes` | Sum of the `Buffer` byte lengths inside the payload, not the packet size. An event with buffers says `bytes`; an event without buffers says `params` and gives the parameter count |
| summary | `5 number columns x 5` | Shape of the numeric list parameters, with no values |
| label | `Electroduende, ...` | One text parameter of 2 to 40 letters, digits, space, `_`, `-`, `.` |

The line is cut at 160 characters (`_MARKET_WATCH_MAX_LINE_LENGTH`). The longest line in the sample is 98 characters, so none was cut.

## Codes seen

- `code 1` — 1952 lines. Always readable. Shapes from 1 to 6 number columns,
  first column 3 to 63 long.
- `code 0` — 6 lines, all `96 bytes, unreadable`, at 20:32:50, 20:34:04,
  20:34:17, 20:35:41, 20:36:25 and 20:36:47. They are the only lines that are
  not code 1. The log does not say what code 0 is.
- No `market codes` summary line is in the file, although a new code should
  write one.

## Real lines

```
2026-12-12 20:32:50 | market | code 0, 96 bytes, unreadable
2026-12-12 20:39:22 | market | code 1, 14 bytes, readable: 5 number columns x 5
2026-12-12 20:39:22 | market | code 1, 74 bytes, readable: Kabbasikk, 3 number columns x 10
2026-12-12 20:39:11 | market | code 1, 7 params, readable: 2 number columns x 10
```

The text labels read like player names (`Kabbasikk`, `9I8`), not item names.
An item name is not in any line.

## Summary grammar

| Form | Meaning | Count in sample |
| --- | --- | --- |
| `K number columns x L` | `K` parameters hold a flat list of at least 3 numbers, all numeric. `L` is the length of the first such list | 1271 |
| `<text>, K number columns x L` | One text label plus the same. A label can start with a digit, as in `9I8` | 681 |
| `list of N entries (keys)` | A list of dicts with at least 2 numeric fields | 0 |
| `key=value` | A nested dict with a price/quantity key word | 0 |
| `unreadable` | No readable part and 8 or more parameters, or 32 or more buffer bytes | 6 |

## What the feed does not give

- No item id and no item name.
- No price, no amount or count.
- No quality, no enchantment, no tier, and no item id that could hold a tier.
- No buy/sell side.
- No city or market.
- No kind: event, request and response all leave the same `code N` line.

So the log records the shape of market messages, not their content. More lines
of the same writer add no field.

## Market identity

A market line has no zone. The app can know the market only from its own zone
state: a join response sets `map_id` from parameter 8, a transition response 41
sets `map_id`, and `zones.json` gives the name. `Caerleon Market` is map `3005`
(type `PLAYERCITY_BLACK_ROYAL_NOFURNITURE`); `Merlyn's Rest` is `1012`. A log
file has no zone stamp, so a line alone cannot be placed in a market.

The feed stores the plain city name. A market or portal zone name and its map
id are mapped to that name, so `0007` and `Thetford Market` both become
`Thetford`. This keeps the city tick boxes working when a reply comes from a
market sub-zone.

## Unknowns

- Which code 0 line is a market reply, and what its 96 bytes hold.
- Which parameter is the item column, the price column, the amount column,
  quality, enchantment or tier.
- Whether a price is per unit or per stack.
- Whether buy and sell orders arrive as separate replies.
- Why no `market codes` summary line was written.
- Whether code 1 lines during page flips are market data or unrelated events.

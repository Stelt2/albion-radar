# Radar window and auto move

`ass_radar/relay/gui.py` holds `RadarGui`, a Tkinter window with five tabs.
It draws the map, selects resources, walks to them with a virtual Xbox pad,
casts spells in a fight and reports an inventory session.

This page lists the controls, the constants and the auto-move state machine.
The window was read from source, not opened while writing this page.

## Layout

| Part | Contents |
| --- | --- |
| Header (72 px) | Hexagon mark, `ASS RADAR`, `Live resource tracking`, **Start game**, feed pill, player alert pill |
| Status bar (34 px) | One line of mono text: zone, position, health, counts, zoom, revision, phase |
| Left rail | Scrollable blocks MAP (VIEW, LAYERS), RADAR (RESOURCE FILTER, TIERS, RADAR FILTER), OVERLAY (OVERLAY), and pinned **Repath** and **Start auto move** |
| Map panel | `TACTICAL MAP` strip and a canvas |
| Tabs | **Radar**, **Overview**, **Combat**, **MARKET**, **Settings** |

Window defaults: width `min(1280, max(1000, 0.86 * screen_w))`, height
`min(920, max(700, 0.86 * screen_h))`, minimum size 980x680.

## Controls

### Rail blocks

The settings are grouped into five blocks. A click on a block heading opens or
closes it. The arrow shows the state: `▾` open, `▸` closed.

| Block | Sections inside | Open on a first start |
| --- | --- | --- |
| MAP | VIEW, LAYERS | yes |
| RADAR | RESOURCE FILTER, TIERS, RADAR FILTER | yes |
| OVERLAY | OVERLAY | no |

A block only groups and hides its sections. Every section keeps its own title
and its own controls, so a setting does not change when it moves into a block.
The rail keeps its width, its scroll bar and its card style.

The open state of each block is saved under `rail_blocks` and restored at
start. A settings file from before the blocks loads the defaults above. A saved
`app` block from an older file is ignored.

The pinned **Repath** and **Start auto move** buttons stay at the bottom of the
rail and are always visible. The combat controls are on the Combat tab, so the
rail has no COMBAT or AUTO MOVE block.
Starting auto move restores and focuses the game window when Windows permits it.

The Settings tab holds the rest: the legend, the alerts, the sound, the log,
**Node priority**, **Heightmap pad**, **Require mount to walk** and **Avoid
mobs**. The rail has no ALERTS block, because
the alert settings sit with the sound settings on that tab.

### VIEW

| Control | Effect |
| --- | --- |
| **Fit to screen** | Zooms so the rotated zone fits and centres the view |
| **Reset view** | Zoom 1.0, pan 0, camera centre on the player |
| **Zoom** | Slider from 0.1 to 6.0 |

### LAYERS

Eight checkboxes: Map background, Height mask, Labels, Players, Mobs,
Resources, Chests, Objects. Each change saves the settings.

### RESOURCE FILTER

| Control | Effect |
| --- | --- |
| Filter list | `all`, `fiber`, `hide`, `log`, `ore`, `rock` |
| **Path to resource** | Turns targeting and auto move on or off |
| **Prefer higher tier** | Off by default; saved as `prefer_higher_tier` |

**Prefer higher tier** changes only the order of the pick. With the switch on,
the type order of **Node priority** still decides which type comes first. Inside
the type, the pick takes the highest tier it can see (T8 before T7). Inside one
tier, the nearest node wins. The TIERS chips still decide which nodes are
allowed, so a tier that is not ticked is never picked. With the switch off, the
pick takes the nearest allowed node, or the first type of **Node priority**.

**Node priority** and **Heightmap pad** are on the Settings tab. They are set
once, not while playing.

### TIERS

One row per resource type with T2 to T8 chips, plus the ENCHANT chips. These
gate auto move only.

- A ticked tier limits that type to the ticked tiers.
- A type with no tick is open to all its tiers.
- Tiers do not hide markers. The RADAR FILTER chips do.

### RADAR FILTER

The same chips, for drawing only. The note in the window says:
`Hides nodes on the map. Auto move ignores this filter. T4.1 is tier 4 with enchant 1.`

### OVERLAY

| Control | Effect |
| --- | --- |
| **Floating overlay** | Opens or closes the always-on-top window |
| Size | Small 220x190, Medium 300x250, Large 420x340 |
| Opacity | Slider from 30 to 100 percent, default 85 |

The note in the window says:
`The overlay needs the game in windowed or borderless mode.`

The overlay repeats the radar map in a small window above the game. It has no
title bar where Tk allows `overrideredirect`, and it takes no focus and binds
no key, so the game keeps the keyboard. Drag it to move it. Click `×`,
right-click it, or use its close button to close it; the switch then turns off.

The map is the same zone image, height mask and zoom as the main window, drawn
with `DrawImageMapTransform.render_map_with_overlay` at the overlay size. The
route line goes above the map and under the markers, and both windows draw it
with `draw_route_line`, so the colour, the width and the dash are the same. The
route is empty when there is no route, and then no line is drawn.

The markers are the ones the main map draws: `_visible_markers` applies the
LAYERS switches and the RADAR FILTER tiers once, and the canvas and the overlay
both read that result. A node that is hidden in the main window is hidden in
the overlay too.

The bottom line shows the newest alert: the player distance, a rare node or boss,
or `UNDER ATTACK`. The line reads `no alerts` when nothing is active.

The overlay paints on a timer of `OVERLAY_TICK_MS` (100 ms, about 10 frames per
second). A snapshot only replaces the state it will draw, so a burst of updates
costs one frame. The map picture is rendered again only when the zone, the
layers, the view or the size changes.

### Map canvas

| Input | Effect |
| --- | --- |
| Drag | Pan |
| Wheel | Zoom by 1.12 per step, clamped 0.1 to 6.0 |
| Right-click a resource | Select it (24 px pick radius) |
| Right-click empty space | Clear the selection |
| Double-click | Reset view |
| Mouse move | Show the cursor world position in the status bar |

### Header

- The feed pill shows `RADAR WAITING`, `RADAR LIVE` or `RADAR STALE`. Live means
  a snapshot arrived in the last second.
- The alert pill shows `PLAYER · <distance>` and is hidden when no player is in
  range.
- **Start game** starts the client, shows `Starting...`, and re-enables when the
  feed is live or after 60 seconds.

### Overview tab

| Element | Content |
| --- | --- |
| **Reset session** | Restarts the timer and the item count |
| Cards | ITEMS GATHERED, ITEM TYPES, TOP ITEM, SESSION TIME, SESSION ITEMS, ITEMS / HOUR |
| Family cards | FIBER, HIDE, LOG, ORE, ROCK totals |
| Table | ITEM, TIER, AMOUNT, SHARE with a 12-cell bar |

The session starts when the window opens. The item count adds the growth of
each inventory amount, so loot and bought items count too. The hourly rate shows
a dash until 60 seconds have passed and read the value only when items exist.

### Combat tab

| Control | Effect |
| --- | --- |
| **Cooldown-aware casting** | Enables casting during auto move |
| One row per spell | ON, button, cooldown seconds (0 to 300, step 0.5), next cast seconds (0 to 10, step 0.1), CONFIRM |

Default spells, from `DEFAULT_ROTATION`:

| Name | Button | Cooldown | Cast time | Confirm |
| --- | --- | --- | --- | --- |
| `spell_1` | `x` | 8.0 | 0.0 | off |
| `spell_2` | `y` | 12.0 | 0.0 | off |
| `spell_3` | `b` | 15.0 | 0.0 | off |

X, Y and B are the main-hand spell slots in the game's controller layout.
The snapshots now carry a `combat` object with the real cooldowns from
SpellCooldownUpdate (249) and energy from EnergyUpdate (8). When the feed has a
cooldown for a spell slot, casting uses it; otherwise the local timer is kept.

### Dismount ability

The **DISMOUNT ABILITY** card on the Combat tab presses LT once at a resource
node where the character is attacked.

| Control | Default | Range | Saved key |
| --- | --- | --- | --- |
| **Press LT when attacked at a node** | off | | `dismount_ability` |
| **Dismount cooldown** (s) | 5.0 | 0 to 30, step 0.5 | `dismount_cooldown` |
| **Ability cooldown** (s) | 0.0 | 0 to 120, step 0.5 | `ability_cooldown` |

The arrival at the node is the dismount, so the dismount cooldown starts there.
The press needs all of these:

1. The switch is on and auto move runs.
2. The phase is `gathering` at the node of the press.
3. The bot fights a mob that it tracked itself, so a leftover `underAttack`
   flag does not count.
4. The dismount cooldown is over, and the ability cooldown allows it.
5. The return-to-dismount path is not running. The `mounted` flag does not gate
   the press: a character keeps its mount while it gathers, and the LT press is
   the dismount, so a feed that still says `mounted` is the normal case.

The press uses the same pad as the mount bumper: `press_left_trigger()` holds
the left trigger at full for 0.5 s, then releases it. The mount bumper keeps its
0.15 s tap. One press
per node. The status line shows `Under attack; pressing LT`. After the press the
bot waits 2 s and sends no key: no walk, gather press, spell or mount key. The
gather state is kept, and the gather goes on after the wait. The node state is
dropped when the node ends, on stop and
on a zone change, so a press is never sent late at another node. The mount flag
keeps it: a character that gathers stays mounted.

With **Debug log file** on, the run log gets one line per LT attempt and per
skip, for example `LT skip: dismount cooldown 3.1 s (mounted=True)`,
`LT skip: returning to mount (mounted=True)` and `LT press: node 1988,
mounted=True`. A line is written only while the bot tracks a fight or when a
press is due, and the same skip reason is written once, so a cooldown that runs
for several seconds does not fill the log.

### Auto defense

The **AUTO DEFENSE** card on the Combat tab fights back when the character is
attacked while gathering, then returns to the same node.

| Control | Default | Range | Saved key |
| --- | --- | --- | --- |
| **Auto defense** | off | | `auto_defense` |
| **Retreat health (%)** | 30 | 5 to 90, step 5 | `retreat_health_percent` |
| **Potion button** | `off` | `off`, `dpad_up`, `dpad_down`, `a`, `b`, `x`, `y`, `left_thumb` | `heal_potion_button` |
| **Interrupt spell** | `spell_3` | `off`, `spell_1`, `spell_2`, `spell_3` | `interrupt_spell` |

With the switch on, an attack while gathering at the node stops the harvest at
once and drops the walk route. An attack while walking on the route (travel
before or after a node) does not start auto defense: no fight, no target, no
spell, no retreat, no potion, and the walk keeps going. The bot does not pause
the route or the mount check for that hit. It arrives at the node and starts
gathering. Defense starts only after the arrival gather press went out, and
only if the character is still attacked while gathering. The bot saves the node it was gathering and picks a
target: the attacker from the combat feed first, then the closest hostile mob
or player inside **Range**. If the feed says the character is mounted, auto defense presses the
mount/dismount key first. It waits for the feed to show the character on foot
(1.5 s timeout fallback) before it picks the target, casts a spell or presses
the potion. On foot it attacks at once. A cast uses the feed cooldown for each
spell slot and waits when the feed energy is 0. Casts are blocked while events 165 or 166
report a stun or a knockdown. A dangerous enemy cast (CastStart 14 with
target you or a true parameter) makes the interrupt spell cast at once when it
is ready. A potion on the saved button is pressed once below 45% health, with
a 20 s wait between presses.

An attacker is gone when it has not hit the character for 3 s, is dead or
unconscious, or has moved out of **Range**. The fight ends then even when
InCombatStateUpdate (277) is still true, and the old hit cannot start a new
fight. A fresh hit starts defense even when its recorded attacker id does not
match a nearby marker, or when only `underAttack` is fresh with its timestamp;
the target pick then uses the closest live hostile. The fight also ends when
Died (164) removes the attacker, when it leaves combat (InCombatStateUpdate 277
is false), or when it leaves the feed and range. The
bot does not remount while event 277 says in combat. After the kill it checks
for another hostile inside **Range** and goes on fighting if one is there. When
the fight ends it returns to the saved node, waits for `mounted` before the
walk when **Require mount to walk** is on, walks back, and starts gathering the
same node again.

The retreat rule runs when health falls below **Retreat health (%)**, or when
two or more attackers hit the character in the last 5 s. Without attacker ids
it also retreats when two or more hostiles are inside **Range** while under
attack. Once retreat starts, it stays on with one fixed direction until health
is back above the threshold or the enemies are gone, with a 1 s hold and a
1.5 s cooldown so the stick does not flip. While retreating the bot moves away
from the threat and sends no spells.

Auto defense owns movement while it is active. The walk route and the return
to the mount are off from the start of the fight until it ends. While fighting
the character stands still and casts. The walk back to the node starts only
when the target is dead or combat has ended, no hostile is near, and the
character is not retreating.

### MARKET tab

The tab holds every market piece: the filters, the flip table, the cart and the
log. It scrolls when the window is small.

**Filters** card: **Tier** (`All`, 4 to 8), **Enchant** (`All`, 0 to 3),
**Quality** (`All`, 1 to 5), **Min profit** -10000000 to 10000000 and default
-10000000, **Max age (min)** 1 to 10080 and default 1440, **Market tax** 4 to 8
and default 8, **Premium**, **Sell order (2.5% fee)**, **Find flips** and
**Auto refresh** (on by default). The city tick boxes are split into **Buy in**
and **Sell in**, each with Martlock, Bridgewatch, Fort Sterling, Lymhurst,
Thetford, Caerleon and Black Market, all ticked. The values are saved as
`market_tier`, `market_enchant`, `market_quality`, `market_buy_cities`,
`market_sell_cities`, `market_min_profit`, `market_max_age`, `market_tax`,
`market_premium`, `market_setup_fee` and `market_auto_refresh`.
**Premium** sets the tax to 4. **Sell order (2.5% fee)** adds the setup fee to
the sell side.

**Find flips** reads the stored prices and fills the table with the rows that
match the filters. **Auto refresh** does the same every 2 s while **Market
watch** is on. The table holds at most 300 rows. Columns: `Item`, `Tier`, `Ench`, `Qual`,
`Buy city`, `Buy price`, `Sell city`, `Sell price`, `Profit each`, `Profit total`,
`Size` and `Age`. `Qual` is the short form `N1` to `M5`; the empty line uses the full word
and number, for example `Excellent 4`. The item name comes from the shipped
AlbionFlipper list (`ass_radar/relay/data/items.txt`, MIT). A missing list or an
unknown id shows a readable id. A click on a heading sorts by that column and shows `▲`; a second click
reverses the order and shows `▼`. The default is `Profit total`, highest first, so
a loss sits at the bottom. A loss row uses the danger colour for its text. Rows
use the two existing panel colours in stripes.

When the table is empty, one muted line under it says what is missing: no prices
yet, no city sell offers, no buy orders, or all prices older than the max age.
If a city sell offer and a buy order are close, the line names the item, the
city and the side that is missing, for example `no buy order in Fort Sterling`,
or the field that differs, for example the enchantment or the quality.

The narrow first column holds a `+`. A click on that cell adds the row to the
cart. A double-click anywhere on the row does the same. A single click on any
other cell copies its text and the status bar says `Copied: <text>`.

The **CART** panel is below the table. It lists the added rows with the same
name and the same **Tier**, **Ench** and **Qual** text, and their **Buy cost**,
**Sell value**, **Profit total** and **Size** sums. **Remove** drops the selected
row and **Clear cart** drops every row. The cart lasts while the window is open;
it is not saved. It survives **Find flips** and a refresh. A row leaves the cart
when its city price is older than **Max age**.

The **LOG** card holds **Market watch**, the packet and code summary, the parsed
offer count, the dump path, **Save market dump** and **Clear**. With the switch
on, the relay writes a full dump to `~/.ass_radar/logs/market-dump.log`. One line
holds one message: the time, the code, the kind, the byte size and every
parameter as `key=value`. A new code also writes one
`code N first seen, params <keys>, sample <text>` line. The file opens when the
switch turns on, flushes every line and closes when the switch turns off. At
20 MB it stops. **Save market dump** writes the detail lines to
`~/.ass_radar/logs/market-dump-<timestamp>.log` and shows the path in the status
bar. **Clear** empties the watch, the prices, the table, the cart and the log.

A flip buys a city sell offer and sells into a buy order in another city or in
the Black Market. A buy order is `AuctionType "request"`. The Black Market is
the order with `BuyerName "@BLACK_MARKET"`; any other buy order is a city
instant-sell price. The buy and sell city must differ. The order must have the
same item group and `EnchantmentLevel`, and its `QualityLevel` must be at or
below the item quality. An `@3` suffix on the item id does not change the group.
The best order has the highest `UnitPriceSilver`. Selling into a buy order costs
the sales tax, plus the 2.5% setup fee when **Sell order (2.5% fee)** is on;
buying costs only the listed price. A price older than **Max age** is ignored,
and **Age** uses the older of the two prices.

The row and the city filter use the plain city name. A market or portal zone
name and its map id, for example `Thetford Market` or `0007`, show as
`Thetford`.

### Settings tab

The tab holds the settings that are not used while playing. It scrolls when the
cards are taller than the window.

| Card | Controls |
| --- | --- |
| RESOURCE FILTER | **Node priority** text field (`empty = nearest`), **Heightmap pad** 0 to 8 cells, **Skip nodes with 4 charges or less** 0 to 50, default 4 |
| LEGEND | Colours of You, Players, Mobs, Resources, Chests, Objects |
| ALERTS | **Player alert**, **Rare node alert**, **Range** |
| SOUND | Sound choice (`bell`, `low`, `mid`, `high`), **Volume** 0 to 100, **Mute**, **Test sound** |
| LOG | **Debug log file**; one line per action in `~/.ass_radar/logs`. **Market watch** switch, off by default |
| PHONE PANEL | **Phone panel** switch, the address for the phone, **PIN** of 4 digits |

**Skip nodes with 4 charges or less** keeps the next-node pick away from a
node that has few charges left. The value is saved as `min_node_amount`. A
node at or below the value is removed from the candidates, next to the tier
ticks and before the type order and the tier pick, so the bot never routes to
it. A node without an `amount` field, or with a bad value, is never skipped.
At 0, only a node at 0 charges is skipped. This rule only changes the target
choice: a gather that already started finishes its node, even when the count
drops to 4 or below. When every node in view is skipped, the pick gives
nothing and the status says `No full enough node in view`.

**Market watch** is a debug switch, saved as `market_watch` and off by default.
With the switch on, the relay records each event that could carry market data in
a ring buffer of at most 500 lines: the event code, the byte or parameter size,
and any readable part. An unknown event with many parameters or a long payload
is recorded as `code N, M bytes, unreadable`, because it may be the encrypted
market reply. Each line also goes to `~/.ass_radar/logs/run.log`. With the
switch off the relay records nothing.

**Player alert** plays a bell and flashes the header when another player comes
inside the range. **Rare node alert** does the same for a tier 7 or 8 node or a
boss. **Range** is in world units, 5 to 500, step 10, default 60.

The ALERTS card sits just above SOUND, so the alert settings and the sound
settings stay together.

No saved key, default or behaviour changed when these cards moved. The RESOURCE
FILTER section keeps its name in both places: the filter list and **Path to
resource** in the rail, the other two controls in this tab.

### Phone panel

The **PHONE PANEL** card on the Settings tab opens a small control page for a
phone on the same wifi. The card shows the address to type, for example
`http://192.168.1.42:8765`. The address is read from the machine, not typed in
and not hardcoded.

| Control | Effect |
| --- | --- |
| **Phone panel** | Starts or stops the server; off by default, saved as `phone_panel` |
| Address line | The URL for the phone, or `Off` |
| **PIN** | 4 digits, saved as `panel_pin` |

The server is `http.server` from the standard library, on port 8765, on all
interfaces. It runs on its own daemon thread, so it never blocks the map or the
gamepad. The switch stops it, and so does the window close, next to the overlay
stop. With the switch off the app works as before.

The page is one HTML file with its own inline CSS, dark like the window. It
shows the status line, the session time, items per hour, the player count and
whether auto move runs. It has **Start auto move**, **Stop**, **Repath**, and
switches for **Floating overlay**, **Player alert**, **Rare node alert** and
**Require mount to walk**. Every 2 seconds it refreshes only the status block,
so the buttons do not move.

Each press calls the same code as the window control, on the app's main thread
with `after(0, ...)`. The server thread never calls Tk. The page shows a short
reply, for example `auto move started`. A press that changes nothing, such as
Start while auto move already runs, is ignored and says so.

The page asks for the PIN once and keeps a cookie. Three wrong tries block that
phone for 30 seconds. No PIN appears in the page source. Only `/`, `/login`,
`/state.json` and `/action` answer; any other path gives 404, and no file, no
setting and no secret is served.


## Auto move

### Phases

```
travel --(arrive)--> gathering --(end)--> post_gather --(0.5 s)--> travel
```

The status line prefixes the phase: `Auto: travel`, `Auto: gathering`,
`Auto: post-gather`, then the target label.

### Travel

`_update_resource_path` runs on each poll when no fight pauses the bot.

1. Stop when **Path to resource** is off.
2. Ensure the route grid exists for the zone. `build_route_grid` turns the
   height mask into one cell per `ROUTE_GRID_STEP` mask pixels (4). A cell is
   blocked when any mask pixel in it is blocked, so a thin pink wall never
   disappears in the coarse grid. **Heightmap pad** erodes the walkable area by
   that many cells, so a route keeps a margin from a wall.
3. Require `localPlayer.x` and `y`.
4. Select a target with `_select_target_resource`. The charge limit removes a
   node at or below `min_node_amount` next to the tier ticks, before the
   nearest pick, and a retained target that drops to the limit is dropped. If
   every node in view is removed by that limit, the pick gives nothing and the
   status says `No full enough node in view`.
5. Convert start and goal to grid cells with `world_to_grid`.
6. Repath when the goal cell changed, no route exists, or the first waypoint
   moved more than 8 cells. The search runs at that moment, not on every poll.
7. Run `route_on_grid`: plain A* on the 8 neighbours of a cell. A diagonal step
   needs both side cells walkable, so a corner is never cut. The player's own
   cell and the target cell are allowed even when the mask marks them blocked.
   The search stops after `ROUTE_MAX_EXPANDED` cells. With **Avoid mobs** on
   (off by default), each cell within `MOB_AVOID_RADIUS_CELLS` (3) of a mob
   gets `MOB_AVOID_PENALTY` (12) extra cost. The route goes around a mob when
   a detour exists, and still reaches a node next to one. When a mob moves
   near the route, the route is computed again, at most once per
   `MOB_REPATH_SECONDS` (1 s).
8. A search with no route shows `No walkable path to target`, sends no stick
   input, and marks the id in `_no_route_ids`. The pick then takes the next
   node, and that node is never picked again in the session.
9. Convert cells back with `grid_to_world` and add the node itself as the last
   aim point when it is farther than the arrival radius and that straight leg
   stays on walkable ground.
10. Compute directions with `compute_movement_step`.
11. On arrival inside the gather reach, start gathering.

The pink cells of the height mask are the blocked cells. The map draws them,
and the route search reads the same mask, so the drawn line cannot cross one.
The line the map and the overlay draw is `_route_points`, and it is built from
`_waypoints`, the same cells the bot walks. When a zone has no height mask,
the route is the straight line from the player to the target and the status
says `No walk mask for this zone` once.

Target choice:

- The explicitly right-clicked id wins while it is still allowed.
- Otherwise the nearest allowed resource wins.
- The filter, the display filter and the tier ticks apply.
- The current target is kept until the nearest is better by 1.1 times plus 0.25
  cell, which stops target flapping.
- A node with no charges is skipped with `Skipping T5 log: no charges left`.

Progress guard: a node with no movement for 3 seconds (more than 0.15 cell) is
skipped. A start blocked for 0.8 seconds within 2 cells is either an arrival
(inside the reach) or a blocked route with status `blocked at ...`.

### Gathering

`_begin_gathering`:

1. Skip a node with `amount <= 0`.
2. Release the stick.
3. Record the target, the cluster ids within 1.0 unit and the nearby ids within
   4.0 units.
4. Reset counters and snapshot the inventory.
5. Set the phase and the status `Gathering T5 log`.
6. Schedule the gather press after 0.5 seconds.

`_update_gathering`:

- Press right bumper while the node reports charges.
- A node that leaves the feed or reports `amount <= 0` ends the gather.
- With no amount data, a vanished cluster ends it.
- A vanished nearby node causes another press.
- Out of reach, correct the position for up to 8 steps with 0.15 s settle time.
- A fight pauses the gather; the gather starts again after it.
- No charge or item progress for 4 seconds causes another press.
- Abandon after 12 presses, 4 dry presses or 120 seconds, then report the
  charges left.

### Post-gather

`_start_post_gather`:

1. Release the stick.
2. Tap left-stick click.
3. Set `post_gather`.
4. Mark the gather cluster unreachable for a while.
5. Wait 0.5 seconds, then pick the next node.

The next path is prepared during the gather (pre-path). The stored route is
reused when its start is within 2 cells.

### Combat pause

When `localPlayer.underAttack` turns true:

- Send no stick input and no gather press.
- Remember that the gather must resume.
- Clear progress tracking.
- Show `Combat: auto movement paused`.
- Do not repath.

When the flag clears, travel sends the same route again, or the gather starts
again on the same node. The gather gets a fresh retry budget after the fight
(presses, dry presses, corrections and the start time), and the arrival press
is held back while the fight runs. A fight does not make the bot pick the next
resource: the same node is finished first.

### Mount recovery

When the character dismounts during a fight, or within 10 seconds after it:

1. Record the spot and remember that the mount was lost.
2. Keep the stick neutral while the fight lasts.
3. Walk back with A* to within 1.5 cells.
4. Release the stick and press right bumper.
5. Wait 2 seconds per try, up to 3 tries and 20 seconds total.
6. On success, clear the old route and carry on.
7. On failure, show `Could not mount...` and continue on foot.

A lost mount also gates every walk: `_ensure_mounted_for_walk` holds the stick
while the return path runs, and it waits for `mounted` true even when the feed
has no mount flag, so the character never walks to the next resource on foot.

### Casting

A cast needs all of these: casting enabled, auto move on, a live feed and
`underAttack`.

1. Pick the first enabled spell whose cooldown is over.
2. Hold its button for 0.25 seconds.
3. Press it again when CONFIRM is ticked.
4. Start the cooldown after the release.
5. Keep 0.15 seconds between actions.
6. Wait `cast_time` before the next cast.

The status line names the spell and the wait.

### Pad gating

`_update_virtual_gamepad` releases the pad and sends nothing when:

- a cast is held,
- auto move is off,
- a fight pauses movement,
- **Path to resource** is off,
- the route arrived or is unreachable,
- there are no directions,
- the snapshot is older than 1 second.

Otherwise it sets the stick directions with the current speed scale.

### Alerts

`_nearest_player_distance` ignores your own id. The bell plays at most once per
5 seconds. The header flashes every 0.4 seconds while a player is in range. The
pill hides when the nearest player is out of range. Arrival also checks
`underAttack` and rings the bell once.

### Start game

`start_game` calls `launch_game(self._game_path)` once. A second press is
ignored while the game starts. A failed launch shows `Could not start the game`
and frees the button. The button frees itself when the feed is live or after
`GAME_START_TIMEOUT_SECONDS` (60).

## Settings

The window saves to `~/.ass_radar/settings.json` after a 400 ms debounce and on
close. It loads the file at start.

Saved keys:

| Key | Type | Meaning |
| --- | --- | --- |
| `show_map_background` | bool | Map layer |
| `show_height_mask` | bool | Mask layer |
| `show_labels` | bool | Text labels |
| `show_players` | bool | Player layer |
| `show_mobs` | bool | Mob layer |
| `show_resources` | bool | Resource layer |
| `show_chests` | bool | Chest layer |
| `show_objects` | bool | Object layer |
| `path_to_resource` | bool | Targeting and auto move |
| `combat_casting` | bool | Casting switch |
| `dismount_ability` | bool | LT press at an attacked node |
| `dismount_cooldown` | float | Wait from the dismount to the LT press, 0 to 30 |
| `ability_cooldown` | float | Shortest gap between two LT presses, 0 to 120 |
| `player_alert` | bool | Alert switch |
| `player_alert_range` | float | 5 to 500 |
| `phone_panel` | bool | Phone page on port 8765 |
| `panel_pin` | str | 4 digit PIN of the phone page |
| `resource_filter` | str | Filter text |
| `min_node_amount` | int | 0 to 50, default 4; charge limit of a picked node |
| `tiers` | dict[str, list[int]] | Auto-move tier ticks per type |
| `display_tiers` | dict[str, list[int]] | Drawing tier ticks per type |
| `zoom` | float | 0.1 to 6.0 |
| `height_padding` | int | 0 to 8 |
| `spells` | dict[str, dict] | Per spell: `enabled`, `cooldown`, `cast_time`, `confirm` |
| `overlay` | dict | Switch, size, opacity and place; see below |

Each `overlay` object:

| Key | Type | Range or values |
| --- | --- | --- |
| `enabled` | bool | `False` by default |
| `size` | str | `small`, `medium`, `large`; default `medium` |
| `opacity` | int | 30 to 100, default 85 |
| `x`, `y` | int or null | Screen pixels, kept inside the screen |

The overlay opens at start when `enabled` is `true`. A saved place is clamped
so the whole window stays on screen; with no saved place it starts near the top
right corner.

The window size is not saved. That item is still open in `TODO.md`.

## Constants

### Timing

| Name | Value |
| --- | --- |
| `POLL_INTERVAL_MS` | 33 |
| `LERP_ALPHA` | 0.28 |
| `LERP_EPSILON` | 0.01 |
| `GAMEPAD_SNAPSHOT_TIMEOUT_SECONDS` | 1.0 |
| `GATHER_CONFIRM_SECONDS` | 0.7 |
| `GATHER_SETTLE_SECONDS` | 0.15 |
| `GATHER_RETRY_SECONDS` | 4.0 |
| `ARRIVAL_PRESS_DELAY_SECONDS` | 0.5 |
| `POST_GATHER_DELAY_SECONDS` | 0.5 |
| `APPROACH_STALL_SECONDS` | 0.8 |
| `NO_PROGRESS_SECONDS` | 3.0 |
| `UNREACHABLE_RETRY_SECONDS` | 45.0 |
| `CAST_HOLD_SECONDS` | 0.25 |
| `CAST_SPACING_SECONDS` | 0.15 |
| `PLAYER_ALERT_BELL_SECONDS` | 5.0 |
| `PLAYER_ALERT_BLINK_SECONDS` | 0.4 |
| `OVERLAY_TICK_MS` | 100 |
| `SESSION_RATE_MIN_SECONDS` | 60.0 |
| `GAME_START_TIMEOUT_SECONDS` | 60.0 |
| `MOUNT_WAIT_SECONDS` | 2.0 |
| `MOUNT_RETURN_TIMEOUT_SECONDS` | 20.0 |
| `MOUNT_LOSS_GRACE_SECONDS` | 10.0 |

### Gather limits

| Name | Value |
| --- | --- |
| `GATHER_CLUSTER_RADIUS` | 1.0 |
| `GATHER_VICINITY_RADIUS` | 4.0 |
| `GATHER_MAX_PRESSES` | 12 |
| `GATHER_CORRECTION_TRIES` | 8 |
| `GATHER_MAX_DRY_PRESSES` | 4 |
| `GATHER_MAX_SECONDS` | 120.0 |
| `GATHER_CORRECTION_SECONDS` | 0.2 |
| `GATHER_CORRECTION_SPEED` | 1.0 |
| `PREPATH_REUSE_CELLS` | 2.0 |

### Grid and approach

| Name | Value |
| --- | --- |
| `GRID_MAX_SIZE` | 200 |
| `ROUTE_GRID_STEP` | 4 mask pixels |
| `ROUTE_MAX_EXPANDED` | 6000 cells |
| `MAX_HEIGHT_PADDING` | 8 |
| `FINAL_APPROACH_CELLS` | 2.0 |
| `ARRIVAL_RADIUS_CELLS` | 0.4 |
| `GATHER_REACH_CELLS` | 0.8 |
| `WAYPOINT_RADIUS_CELLS` | 0.6 |
| `SLOW_RADIUS_CELLS` | 1.2 |
| `MIN_APPROACH_SPEED` | 0.6 |
| `NO_PROGRESS_EPSILON_CELLS` | 0.15 |
| `MOUNT_REACH_CELLS` | 1.5 |

### Gamepad and colours

| Name | Value |
| --- | --- |
| `GAMEPAD_CREATE_TRIES` | 2 |
| `GAMEPAD_CREATE_RETRY_SECONDS` | 0.4 |
| `RESOURCE_FILTERS` | `("all", "fiber", "hide", "log", "ore", "rock")` |
| `RESOURCE_TYPES` | `("fiber", "hide", "log", "ore", "rock")` |
| `TIER_VALUES` | `(2, 3, 4, 5, 6, 7, 8)` |
| `COLOR_PLAYER` | `#FB7185` |
| `COLOR_MOB` | `#FDBA74` |
| `COLOR_RESOURCE` | `#C084FC` |
| `COLOR_CHEST` | `#F0ABFC` |
| `COLOR_OBJECT` | `#A5B4FC` |
| `PLAYER_ALERT_RANGE_DEFAULT` | 60.0 |
| `PLAYER_ALERT_RANGE_MIN` | 5.0 |
| `PLAYER_ALERT_RANGE_MAX` | 500.0 |

## Drawing order

1. Cached map background and mask overlay (affine transform of the zone image).
2. Zone outline and crosshair.
3. Resource path: a dark 6 px line, a dashed accent 2 px line, a target ring.
4. Markers: objects, chests, resources, mobs, players.
5. Labels: 8 pt mono.
6. Player halo, red rings and `UNDER ATTACK` when flagged.
7. HUD plate at top left: path state and waypoint count.
8. Loot plate at bottom right.

Markers more than 40 px off screen are skipped.

## Public methods

| Method | Effect |
| --- | --- |
| `start_game()` | Start the game once |
| `toggle_auto_move()` | Start or stop auto move |
| `recompute_path()` | Drop the stored route and repath |
| `fit_to_screen()` | Zoom to the zone extent |
| `reset_view()` | Zoom 1 and centre on the player |
| `world_to_screen(x, y)` | Canvas coordinates |
| `screen_to_world(x, y)` | World coordinates |
| `current_movement_state()` | `(dirs, target, arrived, waypoints)` |
| `update_snapshot(snapshot)` | Thread-safe snapshot store |
| `set_status(message)` | Thread-safe status override |
| `close()` | Close from any thread |
| `run(on_close=None)` | Start the window and the poll loop |

## Limits you should know

- There are no keyboard bindings. A stop key is still open in `TODO.md`.
- The window size is not saved.
- The window must be open for auto move; there is no tray mode.
- Auto move needs the game to accept an XInput controller.
- The radar reads packets from the relay; it does not capture them.

## Related reading

- [maps-and-pathfinding.md](maps-and-pathfinding.md): the grid and the stick.
- [mobile-core.md](mobile-core.md): the snapshot fields used above.
- [configuration.md](configuration.md): every setting with its type.

# Maps and pathfinding

This page explains the map files, the coordinate transform, the A* search, the
movement steps and the stick mapping. Together they turn "walk to this node"
into gamepad input.

Files: `ass_radar/relay/map_alignment.py`,
`ass_radar/relay/pathfinding.py`, `ass_radar/relay/gamepad.py`,
plus the data in `zones.json` and `Maps/`.

## Map data

### `zones.json`

Location: repository root. The loader also accepts `zones.js`.

- 1423 entries in a flat object keyed by zone id text.
- Each entry has `name`, `type`, `pvpType`, `tier`, `file` and `bounds`.
- `pvpType` is one of `safe`, `yellow`, `red`, `black`.
- `tier` is 1 to 8.
- `type` has 76 distinct values, for example `PLAYERCITY_SAFEAREA_02`,
  `OPENPVP_YELLOW`, `DUNGEON_BLACK_1`, `ARENA_1V1`.
- `bounds` is `{"min": [x, y], "max": [x, y]}` in world units.
- There is no `image` key. The map image is found by the zone id.

```json
"1000": {
  "name": "Lymhurst",
  "type": "PLAYERCITY_SAFEAREA_02",
  "pvpType": "safe",
  "tier": 1,
  "file": "1000_CTY_FR_AUTO_T1_NON",
  "bounds": {"min": [-305, -305], "max": [295, 295]}
}
```

The parser reads JSON directly. If that fails, it strips JavaScript comments,
an `export default` or `module.exports` prefix, a trailing semicolon, unquoted
keys and trailing commas, then parses again. A missing or broken file gives an
empty map.

An entry may also set `extent`, `center` and a `bounds` object with `min` and
`max` lists. The center and extent overrides win when present.

### `Maps/`

- 1290 files: 856 `.webp` map images and 434 `_height.png` masks.
- A map image is `<stem>.webp`. Its mask is `<stem>_height.png`.
- Stems are zone ids (`1000`, `2249`) or asset names (`DNG-HER-01-MAIN-01`,
  `HIDEOUT-0001a`, `PSG-0001`, `TNL-001`, `CenterCity-DNG-01`).
- 422 map images have no mask.
- The `file` value in `zones.json` is not the image stem. The zone id is.

Image lookup order for a zone:

1. An explicit `--mask` file.
2. A `--mask` folder entry named after the zone or its file.
3. `<stem>_height.png` beside the map image.
4. A `Masks/` or `masks/` folder.
5. `mask.png` in the project root.
6. The map image itself, as a fallback background.

Supported image extensions: `.webp`, `.png`, `.jpg`, `.jpeg`, `.bmp`.

### Zone id variants

`_zone_id_candidates` tries the full id, the part before `@`, and the id with
common suffixes removed. This matches both `1000` and `1000_CTY_FR_AUTO_T1_NON`.

## The map transform

The window mimics the game's `DrawImageMap`: offset `(-adj_x, +adj_y)`, a
rotation of -45 degrees, and a vertical flip. The class is
`DrawImageMapTransform`.

Inputs: `bounds`, `viewport_width`, `viewport_height`, `zoom`, `hx`, `hy` and
`rotation_rad`.

| Property | Formula |
| --- | --- |
| `scale_factor` | `4.0 * zoom` (`BASE_SCALE_PER_ZOOM = 4.0`) |
| `size` | `extent * scale_factor` |
| `adj_x` | `(hx - center_x) * scale_factor` |
| `adj_y` | `(hy + center_y) * scale_factor` |
| `radar_center` | `(viewport_width / 2, viewport_height / 2)` |

World to screen:

```
u1 = (wx - hx) * sf
v1 = (wy + hy) * sf
u2 = u1 * cos - v1 * sin
v2 = u1 * sin + v1 * cos
sx = cx + u2
sy = cy - v2
```

`screen_to_world` is the reverse. The two functions are exact inverses, so a
click maps back to the same world point.

`pillow_affine_coefficients` returns the six numbers for
`Image.transform` that map the output canvas to the source image.
`render_map_image` renders a zone image onto a `#141216` canvas.
`render_map_with_overlay` blends the map and a magenta mask overlay, using
`MASK_OVERLAY_RGB = (217, 70, 239)` at alpha 105 for blocked pixels.

The camera smoothing uses `LERP_ALPHA = 0.28` per poll and stops at
`LERP_EPSILON = 0.01`.

## Walkable grid

The window builds its route grid with
`build_route_grid(image, *, step=MASK_STEP_PIXELS, padding=0, threshold=128)`:

1. Convert the mask to grayscale.
2. Mark each pixel walkable at or above `threshold`.
3. Shrink the mask with `BOX` resampling to one cell per `step` x `step`
   pixels. The GUI uses `ROUTE_GRID_STEP = MASK_STEP_PIXELS = 4`.
4. The block is averaged, so a coarse cell is blocked only when at least
   `ROUTE_BLOCKED_CELL_SHARE` (a quarter) of its pixels are blocked. A wall
   two mask pixels wide fills a quarter of a 4x4 cell and stays a wall, and a
   cell that a thin strip only clips at one corner stays walkable.
5. Apply a minimum filter `padding` times. **Heightmap pad** sets `padding`, so
   each pad step widens the blocked area by one cell.

`load_walkable_grid(..., max_size=...)` still exists for the older callers. It
resizes with bilinear resampling and can thin a small wall, so the window does
not use it for routes.

## A* search

The window uses `route_on_grid(grid, start, goal, *, max_expanded=ROUTE_MAX_EXPANDED, penalty=None)`:

- Plain A* on the eight neighbours of a cell.
- Straight moves cost 1.0, diagonals cost `sqrt(2)`.
- `penalty` maps a cell to an extra cost for entering it. The window passes
  cells near a mob when **Avoid mobs** is on, so the route goes around a mob
  when an open detour exists and still reaches a goal that only costly cells
  lead to. A penalty never blocks a route.
- A diagonal step needs both side cells walkable, so a route never cuts a
  corner.
- The start cell and the goal cell are allowed even when the mask blocks them.
  Every other route cell is walkable, and a diagonal step never clips a corner,
  so no drawn leg passes over blocked ground. A goal that only blocked cells
  surround gives `None`, so a node inside a blocked band is reported as
  unreachable.
- Returns `None` when no route exists or when the search visits more than
  `max_expanded` cells (6000, about 13 ms on a 203x203 grid). A poll is
  therefore never held for long.

`line_cells(start, end)` returns every cell that a straight line touches. A
line that passes exactly through a grid corner touches both side cells there.
The window uses it for the last leg to a node: a leg is refused when it touches
any blocked cell other than the cell it starts in and the cell it ends in.

`astar_path(...)` is kept for older tests and callers that want goal snapping:

- The start snaps to the nearest walkable cell within `nearest_radius`.
- The goal snaps to the nearest walkable cell, or to the closest reachable cell
  within `goal_snap_radius`.
- An unreachable goal returns `[]`.

A clicked map point uses `nearest_walkable_cell` to move the click out of a
blocked cell before the search starts. A node route does not snap: the node's
cell is allowed, and a node that no route can reach is skipped.

Helpers:

| Function | Use |
| --- | --- |
| `world_to_grid(wx, wy, *, center_x, center_y, extent, grid_width, grid_height)` | World point to fractional grid point |
| `grid_to_world(gx, gy, *, ...)` | Grid cell centre back to world |
| `nearest_walkable_cell(grid, x, y, *, max_radius)` | Search ring by ring |
| `line_cells(start, end)` | Every cell a straight line touches, corner clips included |
| `_nearest_reachable_to` | Breadth-first search inside the start's walkable area |

`tests/test_route_on_mask.py` checks the mask grid: a straight route on open
ground, a detour around a wall that stays out of it, a refused diagonal corner,
the pad margin, the cell share rule, a diagonal blocked band that no route point
or drawn leg touches, a target inside the band with no route, a refused leg that
clips a blocked corner, the status and no walk when no route exists, and the
straight line and the once-only status when the mask is missing.
`tests/test_pathfinding.py` checks the goal snapping of `astar_path`.

## Movement steps

`step_toward_waypoint(current_x, current_y, waypoint, *, stop_radius=2.0, deadzone=0.5, slow_radius=0.0, min_speed=0.25)`
returns a `MovementStep`:

| Field | Meaning |
| --- | --- |
| `directions` | Any of `left`, `right`, `up`, `down`, or a mix |
| `dx`, `dy` | Offset to the waypoint |
| `distance` | Straight distance |
| `arrived` | True inside `stop_radius` |
| `speed` | 0.25 to 1.0 when slowing on the last leg |

`compute_movement_step(player_pos, waypoints, *, waypoint_radius=4.0,
final_radius=2.0, deadzone=0.5, final_slow_radius=0.0, min_speed=0.25)`
returns `(directions, remaining_waypoints, arrived, speed)`. It consumes
waypoints inside the radius and keeps going until one is outside it.

The GUI scales these radii by the current cell size in world units, so a zoomed
view does not change the walking distance that triggers an arrival.

## Stick mapping

`directions_to_stick(directions, speed=1.0)` turns world directions into a
screen-aligned stick vector:

- Combine `right - left` and `down - up` into world deltas.
- Rotate by `DRAW_IMAGE_MAP_ROTATION_RAD` (-45 degrees).
- Normalise and scale to `STICK_MAX = 32767` times `speed`.

Examples from `tests/test_gamepad.py`:

| Directions | Stick |
| --- | --- |
| `right` | `(d, -d)` |
| `up` | `(-d, -d)` |
| `left` | `(-d, d)` |
| `down` | `(d, d)` |
| `right` and `down` | `(STICK_MAX, 0)` |
| none | `(0, 0)` |

The rotation is needed because the map is drawn at -45 degrees: "north-east" on
screen is not "up" in world coordinates. Auto move directly changes the yaw
when the character changes direction, so no mouse look is used.

## Virtual gamepad

`VirtualXboxGamepad` wraps `vgamepad.VX360Gamepad`.

| Method | Effect |
| --- | --- |
| `wake()` | Nudges the stick right at 5 percent and releases, so the game sees the pad |
| `set_directions(directions, *, speed=1.0)` | Left stick |
| `release()` | Stick to centre |
| `press_button(name)` | Hold a button |
| `release_button(name)` | Release a button |
| `tap_button(name)` | Press for 0.15 s, then release |
| `set_left_trigger(value)` | 0 to 255 |
| `press_right_bumper()` | Tap `right_shoulder` for 0.15 s |
| `press_left_trigger()` | Hold the left trigger at full for 0.5 s |
| `tap_left_thumb()` | Tap `left_thumb` |
| `close()` | Reset and update the pad |

Button names: `a`, `b`, `x`, `y`, `dpad_up`, `dpad_down`, `dpad_left`,
`dpad_right`, `left_shoulder`, `right_shoulder`, `left_thumb`, `right_thumb`.

Errors:

| Message | Cause |
| --- | --- |
| `Install the optional dependency with \`pip install -e ".[gamepad-windows]"\`.` | `vgamepad` is missing |
| `Could not create the virtual Xbox controller. Install or repair the ViGEmBus driver.` | The driver or the virtual pad failed |
| `Unknown gamepad button: <name>` | A bad button name |

The GUI creates the pad with 2 tries, 0.4 seconds apart, and calls `wake()`.
That retry exists because the first **Start auto move** after a script start
could not connect. The item is fixed and marked done in `TODO.md`.

## Masks in the window

- The mask layer is drawn as a magenta overlay on the map. Only a blocked mask
  pixel gets the pink colour, so pink on the map means no-walk on the grid.
- The grid is rebuilt when the zone changes, the padding changes or the mask is
  replaced.
- A zone with no mask is not routed on the map image. The route is the straight
  line from the player to the target and the status says
  `No walk mask for this zone` once. Add a `_height.png` for that zone, or pass
  `--mask`, to get a real route.

## Related reading

- [gui.md](gui.md): where these functions are called and with what radii.
- [configuration.md](configuration.md): mask, map and zone paths.
- [troubleshooting.md](troubleshooting.md): blocked and missing-route cases.

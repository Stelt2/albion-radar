"""A* grid pathfinding and waypoint movement controller for binary/grayscale masks."""

from __future__ import annotations

import heapq
import math
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFilter

Grid = list[list[bool]]
GridPoint = tuple[int, int]
WorldPoint = tuple[float, float]

_SQRT2 = math.sqrt(2.0)
# One route cell covers this many height-mask pixels. A coarse cell keeps the
# search fast and still small enough to hold a thin wall.
MASK_STEP_PIXELS = 1
# A search that visits more cells than this gives up, so a poll is never held
# for more than a few milliseconds. Real routes on the shipped masks stay well
# below this.
ROUTE_MAX_EXPANDED = 30000
# A route cell covers a block of mask pixels, and the block is averaged. The
# cell is blocked only when at least this share of the block is blocked, so a
# cell that a thin wall only clips stays walkable and the route is not pushed
# off a narrow pass. A strip that fills a quarter of the block still blocks the
# cell, so a wall two mask pixels wide stays a wall.
ROUTE_BLOCKED_CELL_SHARE = 0.25
_NEIGHBORS: tuple[tuple[int, int, float], ...] = (
    (1, 0, 1.0),
    (-1, 0, 1.0),
    (0, 1, 1.0),
    (0, -1, 1.0),
    (1, 1, _SQRT2),
    (1, -1, _SQRT2),
    (-1, 1, _SQRT2),
    (-1, -1, _SQRT2),
)


@dataclass(frozen=True)
class MovementStep:
    """Result of evaluating movement toward a single waypoint."""

    directions: tuple[str, ...]
    dx: float
    dy: float
    distance: float
    arrived: bool
    speed: float = 1.0


def load_walkable_grid(
    image_path: str | Path | None = None,
    image: Image.Image | None = None,
    *,
    padding: int = 1,
    threshold: int = 128,
    max_size: int | None = None,
) -> Grid:
    """Convert a binary/grayscale mask into a 2D walkable grid.

    White/bright pixels (``>= threshold``) become ``True`` (walkable) and
    black/dark pixels (``< threshold``) become ``False`` (blocked). When
    ``padding > 0``, walkable regions are eroded by ``padding`` cells so
    blocked obstacles inflate outward and paths keep wall clearance.
    If ``max_size`` is set and larger dimension exceeds it, the mask is
    downsampled before erosion for faster real-time A* searches.
    """
    if image is None:
        if image_path is None:
            raise ValueError("Provide either image_path or image.")
        with Image.open(image_path) as opened:
            gray = opened.convert("L")
            gray.load()
    else:
        gray = image.convert("L")

    if max_size is not None and max_size > 0 and max(gray.size) > max_size:
        ratio = max_size / float(max(gray.size))
        new_w = max(1, int(round(gray.width * ratio)))
        new_h = max(1, int(round(gray.height * ratio)))
        gray = gray.resize((new_w, new_h), Image.Resampling.BILINEAR)

    if padding > 0:
        for _ in range(padding):
            gray = gray.filter(ImageFilter.MinFilter(size=3))

    width, height = gray.size
    raw = gray.tobytes()
    return [
        [raw[y * width + x] >= threshold for x in range(width)]
        for y in range(height)
    ]


def build_route_grid(
    image: Image.Image,
    *,
    step: int = MASK_STEP_PIXELS,
    padding: int = 0,
    threshold: int = 128,
    blocked_share: float = ROUTE_BLOCKED_CELL_SHARE,
) -> Grid:
    """Build a coarse walkable grid from a height mask.

    One cell covers ``step`` x ``step`` mask pixels. The block is averaged, so
    a cell is blocked only when at least ``blocked_share`` of its pixels are
    blocked: a wall that fills a quarter of the block stays a wall, and a cell
    that a thin strip only clips at one corner stays walkable. The route never
    draws a leg over a cell that this marks blocked (see ``route_on_grid``).
    ``padding`` erodes the walkable area by that many cells, so a route keeps a
    margin from a wall.
    """
    gray = image.convert("L")
    width, height = gray.size
    if width == 0 or height == 0:
        return []

    stride = max(1, int(step))
    columns = max(1, (width + stride - 1) // stride)
    rows = max(1, (height + stride - 1) // stride)
    binary = gray.point([0 if value < threshold else 255 for value in range(256)])
    if (columns, rows) != (width, height):
        binary = binary.resize((columns, rows), Image.Resampling.BOX)
    # A block average of 0/255 values is the walkable share of the block times
    # 255, so one cut-off value blocks every cell above the share. The value is
    # rounded up, so a block with exactly the share blocked still counts.
    share = max(0.0, min(1.0, float(blocked_share)))
    cutoff = 254 if share <= 0.0 else int(math.ceil(255.0 * (1.0 - share)))
    walkable = binary.point(
        [255 if value > cutoff else 0 for value in range(256)]
    )
    for _ in range(max(0, int(padding))):
        walkable = walkable.filter(ImageFilter.MinFilter(size=3))
    raw = walkable.tobytes()
    return [
        [raw[y * columns + x] >= 128 for x in range(columns)]
        for y in range(rows)
    ]


def world_to_grid(
    wx: float,
    wy: float,
    *,
    center_x: float,
    center_y: float,
    extent: float,
    grid_width: int,
    grid_height: int,
) -> WorldPoint:
    """Convert world coordinates ``(wx, wy)`` to continuous grid coordinates ``(gx, gy)``."""
    safe_extent = max(float(extent), 1e-6)
    min_wx = float(center_x) - safe_extent / 2.0
    min_wy = float(center_y) - safe_extent / 2.0
    gx = ((float(wx) - min_wx) / safe_extent) * float(grid_width)
    gy = ((float(wy) - min_wy) / safe_extent) * float(grid_height)
    return (gx, gy)


def grid_to_world(
    gx: float,
    gy: float,
    *,
    center_x: float,
    center_y: float,
    extent: float,
    grid_width: int,
    grid_height: int,
) -> WorldPoint:
    """Convert grid cell coordinates ``(gx, gy)`` back to world coordinates ``(wx, wy)``."""
    safe_w = max(float(grid_width), 1.0)
    safe_h = max(float(grid_height), 1.0)
    safe_extent = max(float(extent), 1e-6)
    min_wx = float(center_x) - safe_extent / 2.0
    min_wy = float(center_y) - safe_extent / 2.0
    wx = min_wx + ((float(gx) + 0.5) / safe_w) * safe_extent
    wy = min_wy + ((float(gy) + 0.5) / safe_h) * safe_extent
    return (wx, wy)


def _nearest_walkable(
    grid: Grid,
    x: int,
    y: int,
    *,
    max_radius: int = 15,
) -> GridPoint | None:
    """Return the closest walkable cell to ``(x, y)`` within ``max_radius``."""
    height = len(grid)
    width = len(grid[0]) if height else 0
    if width == 0 or height == 0:
        return None

    cx = max(0, min(width - 1, x))
    cy = max(0, min(height - 1, y))
    if grid[cy][cx]:
        return (cx, cy)

    for radius in range(1, max_radius + 1):
        best: GridPoint | None = None
        best_dist_sq = float("inf")
        y_min = max(0, cy - radius)
        y_max = min(height - 1, cy + radius)
        x_min = max(0, cx - radius)
        x_max = min(width - 1, cx + radius)
        for ny in range(y_min, y_max + 1):
            row = grid[ny]
            dy = ny - cy
            for nx in range(x_min, x_max + 1):
                if not row[nx]:
                    continue
                dx = nx - cx
                dist_sq = dx * dx + dy * dy
                if dist_sq < best_dist_sq:
                    best_dist_sq = dist_sq
                    best = (nx, ny)
        if best is not None:
            return best
    return None


def nearest_walkable_cell(
    grid: Grid,
    x: int,
    y: int,
    *,
    max_radius: int = 15,
) -> GridPoint | None:
    """Return the closest walkable cell to ``(x, y)`` within ``max_radius``."""
    return _nearest_walkable(grid, x, y, max_radius=max_radius)


def _nearest_reachable_to(
    grid: Grid,
    start: GridPoint,
    target: GridPoint,
    *,
    max_radius: int = 40,
) -> GridPoint | None:
    """Return the reachable cell closest to ``target``.

    The search stays inside the walkable area that is connected to ``start``.
    This pushes a destination that sits inside the height mask out to a cell
    that a path can actually reach.
    """
    height = len(grid)
    width = len(grid[0]) if height else 0
    if width == 0 or height == 0:
        return None

    best = start
    best_dist = _euclidean_distance(start, target)
    seen = {start}
    queue = deque([start])
    while queue:
        cx, cy = queue.popleft()
        for dx, dy, _step_cost in _NEIGHBORS:
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            nxt = (nx, ny)
            if nxt in seen or not grid[ny][nx]:
                continue
            if dx != 0 and dy != 0 and (not grid[cy][nx] or not grid[ny][cx]):
                continue
            seen.add(nxt)
            queue.append(nxt)
            distance = _euclidean_distance(nxt, target)
            if distance < best_dist:
                best_dist = distance
                best = nxt
    if best_dist > max_radius:
        return None
    return best


def _octile_distance(a: GridPoint, b: GridPoint) -> float:
    dx = abs(a[0] - b[0])
    dy = abs(a[1] - b[1])
    return max(dx, dy) + (_SQRT2 - 1.0) * min(dx, dy)


def _octile_xy(x1: int, y1: int, x2: int, y2: int) -> float:
    """Return the octile distance between two cells without building tuples."""
    dx = abs(x1 - x2)
    dy = abs(y1 - y2)
    return max(dx, dy) + (_SQRT2 - 1.0) * min(dx, dy)


def line_cells(start: GridPoint, end: GridPoint) -> list[GridPoint]:
    """Return every cell that the straight line between two cells touches.

    A line that passes exactly through a corner of the grid touches both side
    cells there, so a caller can tell that a diagonal leg clips blocked ground
    that a midpoint sample would miss. The two end cells are always first and
    last. The cells are whole cells, so a caller that holds a continuous grid
    point converts it with ``int(math.floor(value))`` first.
    """
    x0, y0 = int(start[0]), int(start[1])
    x1, y1 = int(end[0]), int(end[1])
    dx, dy = x1 - x0, y1 - y0
    nx, ny = abs(dx), abs(dy)
    sx = 0 if dx == 0 else (1 if dx > 0 else -1)
    sy = 0 if dy == 0 else (1 if dy > 0 else -1)
    cells: list[GridPoint] = [(x0, y0)]
    seen: set[GridPoint] = {(x0, y0)}

    def add(cell: GridPoint) -> None:
        if cell not in seen:
            seen.add(cell)
            cells.append(cell)

    x, y = x0, y0
    step_x = step_y = 0
    while step_x < nx or step_y < ny:
        # The crossing of the next vertical or horizontal cell line, as a
        # share of the whole line. A tie is an exact corner touch.
        cross_x = (2 * step_x + 1) / (2.0 * nx) if nx else math.inf
        cross_y = (2 * step_y + 1) / (2.0 * ny) if ny else math.inf
        if abs(cross_x - cross_y) <= 1e-12:
            add((x + sx, y))
            add((x, y + sy))
            x += sx
            y += sy
            step_x += 1
            step_y += 1
        elif cross_x < cross_y:
            x += sx
            step_x += 1
        else:
            y += sy
            step_y += 1
        add((x, y))
    return cells


def _euclidean_distance(a: GridPoint, b: GridPoint) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _astar_search(
    grid: Grid,
    start: GridPoint,
    goal: GridPoint,
    heuristic: str,
) -> list[GridPoint]:
    """Search from one walkable cell to another. Return ``[]`` if unreachable."""
    height = len(grid)
    width = len(grid[0]) if height else 0
    if width == 0 or height == 0:
        return []
    if start == goal:
        return [goal]

    h_fn = _euclidean_distance if heuristic == "euclidean" else _octile_distance
    open_heap: list[tuple[float, GridPoint]] = [(h_fn(start, goal), start)]
    came_from: dict[GridPoint, GridPoint] = {}
    g_score: dict[GridPoint, float] = {start: 0.0}
    closed: set[GridPoint] = set()

    while open_heap:
        _, current = heapq.heappop(open_heap)
        if current in closed:
            continue
        if current == goal:
            path = [current]
            while current in came_from:
                current = came_from[current]
                path.append(current)
            path.reverse()
            return path

        closed.add(current)
        cx, cy = current
        cur_g = g_score[current]

        for dx, dy, step_cost in _NEIGHBORS:
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            if not grid[ny][nx] or (nx, ny) in closed:
                continue
            if dx != 0 and dy != 0 and (not grid[cy][nx] or not grid[ny][cx]):
                continue

            tentative_g = cur_g + step_cost
            nxt = (nx, ny)
            if tentative_g < g_score.get(nxt, float("inf")):
                came_from[nxt] = current
                g_score[nxt] = tentative_g
                heapq.heappush(open_heap, (tentative_g + h_fn(nxt, goal), nxt))

    return []


def route_on_grid(
    grid: Grid,
    start: GridPoint,
    goal: GridPoint,
    *,
    max_expanded: int = ROUTE_MAX_EXPANDED,
    penalty: Mapping[GridPoint, float] | None = None,
) -> list[GridPoint] | None:
    """Search a route from one cell to another with plain A*.

    Eight neighbours: a straight step costs ``1.0`` and a diagonal step costs
    ``sqrt(2)``. A diagonal step needs both side cells walkable, so a leg never
    clips a corner of blocked ground. The start cell and the goal cell are
    always allowed, because the player can stand in a cell the mask marks
    blocked and a node can sit on one; every other cell of the route is
    walkable, so a drawn leg never passes over blocked ground. A goal that the
    mask blocks gives no route unless a walkable cell reaches it, so a node
    deep inside a wall is reported as unreachable. ``penalty`` adds an extra
    cost for entering a cell, so a route goes around a costly cell when an
    open detour exists and still reaches a goal that only costly cells lead
    to. Returns ``None`` when no route exists, or when the search visited more
    than ``max_expanded`` cells.
    """
    height = len(grid)
    width = len(grid[0]) if height else 0
    if width == 0 or height == 0:
        return None

    start_x, start_y = int(round(start[0])), int(round(start[1]))
    goal_x, goal_y = int(round(goal[0])), int(round(goal[1]))
    if not (0 <= start_x < width and 0 <= start_y < height):
        return None
    if not (0 <= goal_x < width and 0 <= goal_y < height):
        return None
    if (start_x, start_y) == (goal_x, goal_y):
        return [(start_x, start_y)]

    start_index = start_y * width + start_x
    goal_index = goal_y * width + goal_x
    size = width * height
    g_score = [float("inf")] * size
    came_from = [-1] * size
    closed = bytearray(size)
    g_score[start_index] = 0.0
    open_heap: list[tuple[float, float, int]] = [
        (_octile_xy(start_x, start_y, goal_x, goal_y), 0.0, start_index)
    ]
    expanded = 0

    while open_heap:
        _, current_g, index = heapq.heappop(open_heap)
        if closed[index]:
            continue
        if index == goal_index:
            path: list[GridPoint] = []
            node = index
            while node != -1:
                path.append((node % width, node // width))
                node = came_from[node]
            path.reverse()
            return path

        closed[index] = 1
        expanded += 1
        if expanded > max_expanded:
            return None

        cx, cy = index % width, index // width
        for dx, dy, step_cost in _NEIGHBORS:
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            nxt = ny * width + nx
            if closed[nxt]:
                continue
            if nxt != start_index and nxt != goal_index and not grid[ny][nx]:
                continue
            if dx != 0 and dy != 0:
                side_a = cy * width + nx
                side_b = ny * width + cx
                if side_a != start_index and side_a != goal_index and not grid[cy][nx]:
                    continue
                if side_b != start_index and side_b != goal_index and not grid[ny][cx]:
                    continue

            tentative_g = current_g + step_cost
            if penalty:
                tentative_g += penalty.get((nx, ny), 0.0)
            if tentative_g < g_score[nxt]:
                came_from[nxt] = index
                g_score[nxt] = tentative_g
                heapq.heappush(
                    open_heap,
                    (tentative_g + _octile_xy(nx, ny, goal_x, goal_y), tentative_g, nxt),
                )

    return None


def astar_path(
    grid: Grid,
    start: WorldPoint,
    goal: WorldPoint,
    *,
    heuristic: str = "octile",
    nearest_radius: int = 15,
    goal_snap_radius: int = 40,
) -> list[GridPoint]:
    """Compute an 8-directional A* path on ``grid`` (``True`` = walkable).

    Orthogonal moves cost ``1.0`` and diagonal moves cost ``sqrt(2)``.
    Diagonal steps are blocked if either adjacent orthogonal cell is blocked
    to prevent corner clipping. A goal inside the height mask is pushed out to
    the nearest walkable cell that the start can reach, so a destination that
    sits on blocked ground still gives a usable route. Returns ``[]`` when no
    reachable cell lies within ``goal_snap_radius`` cells of the goal.
    """
    height = len(grid)
    width = len(grid[0]) if height else 0
    if width == 0 or height == 0:
        return []

    s_node = _nearest_walkable(
        grid, round(start[0]), round(start[1]), max_radius=nearest_radius
    )
    if s_node is None:
        return []
    goal_cell = (round(goal[0]), round(goal[1]))
    g_node = _nearest_walkable(
        grid, goal_cell[0], goal_cell[1], max_radius=nearest_radius
    )
    if g_node is None:
        g_node = _nearest_reachable_to(
            grid, s_node, goal_cell, max_radius=goal_snap_radius
        )
        if g_node is None:
            return []

    path = _astar_search(grid, s_node, g_node, heuristic)
    if path:
        return path

    # The nearest walkable cell can sit in a separate pocket. Push the goal
    # to the closest cell that is in the same walkable area as the start.
    fallback = _nearest_reachable_to(
        grid, s_node, goal_cell, max_radius=goal_snap_radius
    )
    if fallback is None or fallback == g_node:
        return []
    return _astar_search(grid, s_node, fallback, heuristic)


def step_toward_waypoint(
    current_x: float,
    current_y: float,
    waypoint: WorldPoint,
    *,
    stop_radius: float = 2.0,
    deadzone: float = 0.5,
    slow_radius: float = 0.0,
    min_speed: float = 0.25,
) -> MovementStep:
    """Compute ``dx``, ``dy``, and movement directions toward one waypoint.

    Returns an empty direction tuple and ``arrived=True`` once within
    ``stop_radius``. Outputs cardinal or diagonal combinations of
    ``"left"``, ``"right"``, ``"up"``, and ``"down"``. When ``slow_radius``
    is set, ``speed`` drops below ``1.0`` inside that radius (down to
    ``min_speed``) so the last approach does not overshoot.
    """
    dx = float(waypoint[0]) - float(current_x)
    dy = float(waypoint[1]) - float(current_y)
    distance = math.hypot(dx, dy)
    if distance <= stop_radius:
        return MovementStep(directions=(), dx=dx, dy=dy, distance=distance, arrived=True)

    speed = 1.0
    if slow_radius > stop_radius and distance < slow_radius:
        speed = max(min_speed, min(1.0, distance / slow_radius))

    effective_deadzone = min(deadzone, max(0.0, stop_radius * 0.5))
    dirs: list[str] = []
    if abs(dx) > effective_deadzone:
        dirs.append("right" if dx > 0.0 else "left")
    if abs(dy) > effective_deadzone:
        dirs.append("down" if dy > 0.0 else "up")
    if not dirs:
        if abs(dx) >= abs(dy):
            dirs.append("right" if dx > 0.0 else "left")
        else:
            dirs.append("down" if dy > 0.0 else "up")

    return MovementStep(
        directions=tuple(dirs), dx=dx, dy=dy, distance=distance, arrived=False, speed=speed
    )


def compute_movement_step(
    player_pos: WorldPoint,
    waypoints: Sequence[WorldPoint],
    *,
    waypoint_radius: float = 4.0,
    final_radius: float = 2.0,
    deadzone: float = 0.5,
    final_slow_radius: float = 0.0,
    min_speed: float = 0.25,
) -> tuple[list[str], list[WorldPoint], bool, float]:
    """Advance through ``waypoints`` and emit active movement directions.

    Returns ``(active_directions, remaining_waypoints, arrived, speed)``.
    ``speed`` is a ``0.0``-``1.0`` stick scale that eases the final approach.
    """
    remaining = list(waypoints)
    while remaining:
        is_final = len(remaining) == 1
        threshold = final_radius if is_final else waypoint_radius
        step = step_toward_waypoint(
            player_pos[0],
            player_pos[1],
            remaining[0],
            stop_radius=threshold,
            deadzone=deadzone,
            slow_radius=final_slow_radius if is_final else 0.0,
            min_speed=min_speed,
        )
        if not step.arrived:
            return list(step.directions), remaining, False, step.speed
        remaining.pop(0)
        if is_final:
            return [], [], True, 0.0

    return [], [], True, 0.0

"""A* grid pathfinding and waypoint movement controller for binary/grayscale masks."""

from __future__ import annotations

import heapq
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFilter

Grid = list[list[bool]]
GridPoint = tuple[int, int]
WorldPoint = tuple[float, float]

_SQRT2 = math.sqrt(2.0)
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


def _octile_distance(a: GridPoint, b: GridPoint) -> float:
    dx = abs(a[0] - b[0])
    dy = abs(a[1] - b[1])
    return max(dx, dy) + (_SQRT2 - 1.0) * min(dx, dy)


def _euclidean_distance(a: GridPoint, b: GridPoint) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def astar_path(
    grid: Grid,
    start: WorldPoint,
    goal: WorldPoint,
    *,
    heuristic: str = "octile",
    nearest_radius: int = 15,
) -> list[GridPoint]:
    """Compute an 8-directional A* path on ``grid`` (``True`` = walkable).

    Orthogonal moves cost ``1.0`` and diagonal moves cost ``sqrt(2)``.
    Diagonal steps are blocked if either adjacent orthogonal cell is blocked
    to prevent corner clipping. Returns ``[]`` if unreachable.
    """
    height = len(grid)
    width = len(grid[0]) if height else 0
    if width == 0 or height == 0:
        return []

    s_node = _nearest_walkable(grid, round(start[0]), round(start[1]), max_radius=nearest_radius)
    g_node = _nearest_walkable(grid, round(goal[0]), round(goal[1]), max_radius=nearest_radius)
    if s_node is None or g_node is None:
        return []
    if s_node == g_node:
        return [g_node]

    h_fn = _euclidean_distance if heuristic == "euclidean" else _octile_distance

    open_heap: list[tuple[float, GridPoint]] = [(h_fn(s_node, g_node), s_node)]
    came_from: dict[GridPoint, GridPoint] = {}
    g_score: dict[GridPoint, float] = {s_node: 0.0}
    closed: set[GridPoint] = set()

    while open_heap:
        _, current = heapq.heappop(open_heap)
        if current in closed:
            continue
        if current == g_node:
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
                heapq.heappush(open_heap, (tentative_g + h_fn(nxt, g_node), nxt))

    return []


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

"""Vergleicht zwei lokale Kollisionsmasken und berechnet dieselbe Strecke auf beiden."""

from __future__ import annotations

import argparse
from itertools import pairwise
import json
import math
from pathlib import Path
import sys
from typing import Any

from ass_radar.relay.map_alignment import MapAlignmentManager, ZoneBounds
from ass_radar.relay.pathfinding import (
    Grid, GridPoint, WorldPoint, build_route_grid, grid_to_world, route_on_grid, world_to_grid,
)


def mask_grid(alignment: MapAlignmentManager, label: str) -> tuple[Grid, tuple[int, int]]:
    image = alignment.active_mask_image
    if image is None or not alignment.active_mask_is_explicit:
        raise ValueError(f"{label}: Es ist keine Kollisionsmaske geladen.")
    colors = image.convert("RGB").getcolors(2)
    if colors is None or any(rgb not in ((0, 0, 0), (255, 255, 255)) for _, rgb in colors):
        raise ValueError(f"{label}: Erwartet wird eine binäre Schwarz-Weiß-Maske.")
    return build_route_grid(image), image.size


def cell_at(grid: Grid, bounds: ZoneBounds, point: WorldPoint) -> GridPoint:
    if not all(math.isfinite(value) for value in point):
        raise ValueError("Die Koordinaten müssen endliche Zahlen sein.")
    x, z = world_to_grid(
        *point, center_x=bounds.center_x, center_y=bounds.center_y, extent=bounds.extent,
        grid_width=len(grid[0]), grid_height=len(grid),
    )
    cell_x, cell_z = math.floor(x), math.floor(z)
    if not (0 <= cell_x < len(grid[0]) and 0 <= cell_z < len(grid)):
        raise ValueError(f"Der Punkt {point} liegt außerhalb der Maske.")
    return cell_x, cell_z


def route_length(path: list[GridPoint] | None, grid: Grid, bounds: ZoneBounds) -> float | None:
    if path is None:
        return None
    positions = (
        grid_to_world(
            *cell, center_x=bounds.center_x, center_y=bounds.center_y, extent=bounds.extent,
            grid_width=len(grid[0]), grid_height=len(grid),
        )
        for cell in path
    )
    return round(sum(math.dist(a, b) for a, b in pairwise(positions)), 2)


def compare_masks(
    zone_id: str, variant_path: Path, start: WorldPoint, goal: WorldPoint,
    *, root_dir: Path | None = None,
) -> dict[str, Any]:
    if not variant_path.is_file():
        raise FileNotFoundError(f"Vergleichsmaske fehlt: {variant_path}")

    alignment = MapAlignmentManager(root_dir=root_dir)
    alignment.on_zone_change(zone_id)
    if alignment.active_metadata is None:
        raise ValueError(f"Unbekannte Zone: {zone_id}")
    baseline, dimensions = mask_grid(alignment, "A")
    bounds = alignment.active_bounds

    alignment.on_zone_change(zone_id, mask_override=variant_path)
    variant, variant_dimensions = mask_grid(alignment, "B")
    if dimensions != variant_dimensions:
        raise ValueError(f"Die Masken haben unterschiedliche Abmessungen: {dimensions} und {variant_dimensions}.")

    start_cell = cell_at(baseline, bounds, start)
    goal_cell = cell_at(baseline, bounds, goal)
    blocked, opened = 0, 0
    for row_a, row_b in zip(baseline, variant):
        for walkable_a, walkable_b in zip(row_a, row_b):
            blocked += walkable_a and not walkable_b
            opened += walkable_b and not walkable_a

    paths = []
    routes = {}
    for label, grid in (("A", baseline), ("B", variant)):
        start_open = grid[start_cell[1]][start_cell[0]]
        goal_open = grid[goal_cell[1]][goal_cell[0]]
        path = route_on_grid(grid, start_cell, goal_cell) if start_open and goal_open else None
        paths.append(path)
        routes[label] = {
            "startWalkable": start_open,
            "goalWalkable": goal_open,
            "lengthWorldUnits": route_length(path, grid, bounds),
        }

    return {
        "zone": zone_id,
        "maskPixels": dimensions,
        "boundsXZ": [bounds.min_x, bounds.min_y, bounds.max_x, bounds.max_y],
        "changedCells": blocked + opened,
        "newlyBlocked": blocked,
        "newlyWalkable": opened,
        "routeChanged": paths[0] != paths[1],
        "routes": routes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zone", required=True, help="Map-ID aus zones.json, zum Beispiel 0220.")
    parser.add_argument("--compare", required=True, type=Path, help="Pfad zur binären Vergleichsmaske.")
    parser.add_argument("--start", nargs=2, required=True, type=float, metavar=("X", "Z"))
    parser.add_argument("--goal", nargs=2, required=True, type=float, metavar=("X", "Z"))
    args = parser.parse_args()
    try:
        result = compare_masks(args.zone, args.compare, tuple(args.start), tuple(args.goal))
    except (OSError, ValueError) as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

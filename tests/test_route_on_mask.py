"""Headless tests for the route on a small fake height mask.

The tests do not open a Tk window. They build a mask image, turn it into a
coarse route grid and check the route. The GUI tests build ``RadarGui``
without ``__init__`` and drive ``_update_resource_path``.
"""

import math
import threading
import unittest
from types import SimpleNamespace

from PIL import Image

from ass_radar.relay.gui import MOB_AVOID_RADIUS_CELLS, RadarGui
from ass_radar.relay.pathfinding import (
    MASK_STEP_PIXELS,
    build_route_grid,
    grid_to_world,
    line_cells,
    route_on_grid,
    world_to_grid,
)

MASK_SIZE = 80
STEP = 4
GUI_STEP = MASK_STEP_PIXELS
GUI_GRID_SIZE = MASK_SIZE // GUI_STEP
EXTENT = 1000.0
GRID_SIZE = MASK_SIZE // STEP
# The blocked band of the bug report: a strip of mask pixels that runs from the
# top left corner toward the bottom right and stops, so a route can go around
# its lower end.
BAND_WIDTH = 20
BAND_END = 56


class FakeVar:
    def __init__(self, value) -> None:
        self._value = value

    def get(self):
        return self._value


class FakeButton:
    def __init__(self) -> None:
        self.text = "Start auto move"

    def configure(self, **kwargs) -> None:
        self.text = kwargs.get("text", self.text)


def make_mask(blocked=()) -> Image.Image:
    """Return a white mask with the ``(x, y)`` pixels set to black."""
    image = Image.new("L", (MASK_SIZE, MASK_SIZE), 255)
    pixels = image.load()
    for x, y in blocked:
        pixels[x, y] = 0
    return image


def make_band_mask() -> Image.Image:
    """Return a mask with a diagonal blocked band, like the bug screenshot."""
    image = Image.new("L", (MASK_SIZE, MASK_SIZE), 255)
    pixels = image.load()
    for y in range(BAND_END):
        for offset in range(BAND_WIDTH):
            x = y + offset
            if x < MASK_SIZE:
                pixels[x, y] = 0
    return image


def in_band(gx: int, gy: int, step: int = STEP) -> bool:
    """Return True when the centre of a cell lies in the diagonal band."""
    centre_y = step * gy + step // 2
    return centre_y < BAND_END and 0 <= step * (gx - gy) < BAND_WIDTH


def grid_point_of(point: tuple[float, float]) -> tuple[float, float]:
    """Return the fractional grid point of a world point."""
    return world_to_grid(
        point[0],
        point[1],
        center_x=0.0,
        center_y=0.0,
        extent=EXTENT,
        grid_width=GUI_GRID_SIZE,
        grid_height=GUI_GRID_SIZE,
    )


def cell_of(point: tuple[float, float]) -> tuple[int, int]:
    """Return the grid cell that holds a world point."""
    gx, gy = grid_point_of(point)
    return (int(math.floor(gx)), int(math.floor(gy)))


def make_gui(mask: Image.Image | None = None, *, explicit: bool = True):
    gui = RadarGui.__new__(RadarGui)
    gui._lock = threading.Lock()
    gui._status_override = None
    gui._dirty = False
    gui._status_var = SimpleNamespace(set=lambda _value: None)
    gui._map_alignment = SimpleNamespace(
        active_bounds=SimpleNamespace(extent=EXTENT, center_x=0.0, center_y=0.0),
        active_zone_id="zone",
        active_session_id=1,
        active_mask_is_explicit=explicit,
        active_mask_image=mask,
    )
    gui._grid_zone_key = None
    gui._walkable_grid = None
    gui._grid_width = 0
    gui._grid_height = 0
    gui._mask_missing = False
    gui._mask_notice_shown = False
    gui._mask_padding = 0
    gui._no_route_ids = set()
    gui._avoid_mobs = FakeVar(False)
    gui._route_mob_signature = None
    gui._route_mob_repath_at = None
    gui._path_to_resource = SimpleNamespace(get=lambda: True)
    gui._resource_filter = SimpleNamespace(get=lambda: "all")
    gui._tier_vars = {}
    gui._enchant_vars = {}
    gui._unreachable_ids = {}
    gui._selected_resource_id = None
    gui._target_resource = None
    gui._walk_point = None
    gui._logged_target_id = None
    gui._path_goal_grid = None
    gui._waypoints = []
    gui._route_direct = False
    gui._path_arrived = False
    gui._path_unreachable = False
    gui._final_approach_active = False
    gui._approach_started_at = None
    gui._active_dirs = []
    gui._active_speed = 1.0
    gui._auto_move_enabled = True
    gui._auto_move_phase = "travel"
    gui._auto_move_button = FakeButton()
    gui._gather_target = None
    gui._progress_target_id = None
    gui._last_progress_position = None
    gui._last_progress_at = None
    gui._on_movement_step = None
    gui._last_action = "start"
    gui._prepath_target = None
    gui._prepath_waypoints = []
    gui._prepath_goal_grid = None
    gui._prepath_start_grid = None
    gui._prepath_direct = False
    return gui


def world_point(gx: int, gy: int) -> tuple[float, float]:
    """Return the world point at the centre of a 4-pixel mask block."""
    return grid_to_world(
        gx,
        gy,
        center_x=0.0,
        center_y=0.0,
        extent=EXTENT,
        grid_width=GRID_SIZE,
        grid_height=GRID_SIZE,
    )


def snapshot(target, player, mobs=None) -> dict:
    node = {"id": 1, "type": "log", "tier": 5, "x": target[0], "y": target[1]}
    data = {"localPlayer": {"x": player[0], "y": player[1]}, "resources": [node]}
    if mobs is not None:
        data["mobs"] = list(mobs)
    return data


class RouteGridTests(unittest.TestCase):
    def test_a_straight_route_crosses_open_ground(self) -> None:
        grid = build_route_grid(make_mask(), step=STEP)
        self.assertEqual(len(grid), MASK_SIZE // STEP)
        self.assertTrue(all(all(row) for row in grid))
        path = route_on_grid(grid, (2, 10), (17, 10))
        self.assertIsNotNone(path)
        self.assertEqual(path[0], (2, 10))
        self.assertEqual(path[-1], (17, 10))
        self.assertEqual(len(path), 16)
        self.assertTrue(all(cell[1] == 10 for cell in path))

    def test_a_wall_forces_a_detour_around_it(self) -> None:
        wall = [(x, y) for x in (39, 40) for y in range(0, 60)]
        grid = build_route_grid(make_mask(wall), step=STEP)
        self.assertFalse(grid[5][9])
        self.assertTrue(grid[18][9])
        path = route_on_grid(grid, (2, 10), (17, 10))
        self.assertIsNotNone(path)
        # The route must leave through the open rows below the wall.
        self.assertTrue(any(cell[1] > 14 for cell in path))
        for gx, gy in path:
            if (gx, gy) in ((2, 10), (17, 10)):
                continue
            self.assertTrue(grid[gy][gx], f"route entered blocked cell {(gx, gy)}")

    def test_a_diagonal_corner_is_not_cut(self) -> None:
        grid = [
            [True, False, True],
            [False, True, True],
            [True, True, True],
        ]
        # (0, 0) can only reach (1, 1) on a diagonal, and both side cells of
        # that diagonal are blocked, so no route may be made.
        self.assertIsNone(route_on_grid(grid, (0, 0), (1, 1)))

    def test_a_cell_blocks_only_when_a_large_share_is_blocked(self) -> None:
        # One column of a 4x4 cell is a quarter of it: the cell is a wall.
        share = [(20, y) for y in range(20, 24)]
        self.assertFalse(build_route_grid(make_mask(share), step=STEP)[5][5])
        # One clipped pixel of a cell is a sixteenth: the cell stays walkable.
        self.assertTrue(build_route_grid(make_mask([(20, 20)]), step=STEP)[5][5])

    def test_a_diagonal_blocked_band_is_never_crossed(self) -> None:
        grid = build_route_grid(make_band_mask(), step=STEP)
        path = route_on_grid(grid, (2, 8), (16, 4))
        self.assertIsNotNone(path)
        self.assertGreater(len(path), 10)
        for gx, gy in path:
            self.assertTrue(grid[gy][gx], f"route entered blocked cell {(gx, gy)}")
            self.assertFalse(in_band(gx, gy), f"route point {(gx, gy)} is in the band")
        # The band cuts the top left corner, so the route goes around its end.
        self.assertTrue(any(STEP * gy + STEP // 2 >= BAND_END for gx, gy in path))

    def test_a_line_that_clips_a_corner_touches_the_side_cells(self) -> None:
        # The line from cell (0, 0) to cell (4, 1) passes through the corner
        # where the cells (2, 0) and (2, 1) meet.
        touched = line_cells((0, 0), (4, 1))
        self.assertEqual((touched[0], touched[-1]), ((0, 0), (4, 1)))
        self.assertIn((2, 0), touched)
        self.assertIn((2, 1), touched)
        self.assertEqual(len(touched), len(set(touched)))

    def test_the_pad_margin_keeps_the_route_away(self) -> None:
        mask = make_mask([(21, 21), (22, 21), (21, 22), (22, 22)])
        plain = build_route_grid(mask, step=STEP, padding=0)
        padded = build_route_grid(mask, step=STEP, padding=1)
        self.assertFalse(plain[5][5])
        for gx, gy in ((4, 5), (6, 5), (5, 4), (5, 6)):
            self.assertFalse(padded[gy][gx], f"pad did not widen cell {(gx, gy)}")
        path = route_on_grid(padded, (2, 5), (8, 5))
        self.assertIsNotNone(path)
        for gx, gy in path:
            self.assertFalse(abs(gx - 5) <= 1 and abs(gy - 5) <= 1)


class BandRouteTests(unittest.TestCase):
    def test_the_gui_route_and_its_legs_stay_off_the_band(self) -> None:
        gui = make_gui(make_band_mask())
        start = world_point(2, 8)
        goal = world_point(16, 4)
        gui._update_resource_path(snapshot(goal, start))
        self.assertTrue(gui._waypoints)
        self.assertFalse(gui._path_unreachable)
        for gx, gy in gui._waypoints:
            self.assertTrue(gui._walkable_grid[gy][gx])
            self.assertFalse(in_band(gx, gy, GUI_STEP))
        line = gui._route_points(*start)
        self.assertGreater(len(line), 2)
        for first, second in zip(line, line[1:]):
            for cell in line_cells(cell_of(first), cell_of(second)):
                self.assertTrue(
                    gui._walkable_grid[cell[1]][cell[0]],
                    f"a drawn leg passes over blocked cell {cell}",
                )

    def test_a_leg_that_clips_a_blocked_corner_is_refused(self) -> None:
        gui = make_gui(None)
        gui._mask_missing = False
        gui._grid_width = GRID_SIZE
        gui._grid_height = GRID_SIZE
        gui._walkable_grid = [[True] * GRID_SIZE for _ in range(GRID_SIZE)]
        # The line from cell (0, 0) to cell (6, 2) passes exactly through the
        # corner of the blocked cell (2, 0), which a midpoint sample misses.
        gui._walkable_grid[0][2] = False
        self.assertFalse(
            gui._segment_is_walkable(world_point(0, 0), world_point(6, 2))
        )
        gui._walkable_grid[0][2] = True
        self.assertTrue(
            gui._segment_is_walkable(world_point(0, 0), world_point(6, 2))
        )

    def test_a_target_inside_the_band_has_no_route(self) -> None:
        gui = make_gui(make_band_mask())
        start = world_point(2, 8)
        goal = world_point(8, 6)
        gui._update_resource_path(snapshot(goal, start))
        self.assertEqual(gui._status_override, "No walkable path to target")
        self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._active_dirs, [])
        self.assertTrue(gui._path_unreachable)
        self.assertIn(1, gui._no_route_ids)


class GuiRouteTests(unittest.TestCase):
    def test_the_gui_route_goes_around_the_wall(self) -> None:
        wall = [(x, y) for x in (39, 40) for y in range(0, 60)]
        gui = make_gui(make_mask(wall))
        start = world_point(2, 10)
        goal = world_point(17, 10)
        gui._update_resource_path(snapshot(goal, start))
        self.assertTrue(gui._waypoints)
        self.assertFalse(gui._path_unreachable)
        self.assertIsNone(gui._status_override)
        self.assertTrue(gui._active_dirs)
        for gx, gy in gui._waypoints:
            self.assertTrue(gui._walkable_grid[gy][gx])
        # The drawn line is the walked route, cell for cell.
        line = gui._route_points(*start)
        self.assertEqual(line[0], start)
        self.assertEqual(
            line[1:], [grid_to_world(gx, gy, center_x=0.0, center_y=0.0, extent=EXTENT,
                                     grid_width=GUI_GRID_SIZE, grid_height=GUI_GRID_SIZE)
                       for gx, gy in gui._waypoints]
        )

    def test_no_route_shows_the_status_and_walks_nowhere(self) -> None:
        wall = [(x, y) for x in (39, 40) for y in range(MASK_SIZE)]
        gui = make_gui(make_mask(wall))
        start = world_point(2, 10)
        goal = world_point(17, 10)
        gui._update_resource_path(snapshot(goal, start))
        self.assertEqual(gui._status_override, "No walkable path to target")
        self.assertEqual(gui._waypoints, [])
        self.assertEqual(gui._active_dirs, [])
        self.assertTrue(gui._path_unreachable)
        self.assertIn(1, gui._no_route_ids)
        # The next poll drops the node: it is not picked again this session.
        gui._update_resource_path(snapshot(goal, start))
        self.assertIsNone(gui._target_resource)
        self.assertEqual(gui._active_dirs, [])

    def test_a_missing_mask_gives_a_straight_line_once(self) -> None:
        gui = make_gui(None, explicit=False)
        start = world_point(2, 10)
        goal = world_point(17, 10)
        gui._update_resource_path(snapshot(goal, start))
        self.assertTrue(gui._route_direct)
        self.assertEqual(gui._waypoints, [])
        self.assertFalse(gui._path_unreachable)
        self.assertEqual(gui._status_override, "No walk mask for this zone")
        self.assertEqual(gui._route_points(*start), [start, goal])
        self.assertTrue(gui._active_dirs)
        # The note is shown once, not on every poll.
        gui._status_override = None
        gui._update_resource_path(snapshot(goal, start))
        self.assertIsNone(gui._status_override)
        self.assertEqual(gui._route_points(*start), [start, goal])


class MobAvoidTests(unittest.TestCase):
    def test_a_penalty_makes_the_route_go_around(self) -> None:
        grid = [[True] * 20 for _ in range(20)]
        penalties = {(10, y): 12.0 for y in range(6, 15)}
        plain = route_on_grid(grid, (2, 10), (17, 10))
        avoided = route_on_grid(grid, (2, 10), (17, 10), penalty=penalties)
        self.assertIsNotNone(plain)
        self.assertIsNotNone(avoided)
        self.assertEqual(avoided[0], (2, 10))
        self.assertEqual(avoided[-1], (17, 10))
        self.assertNotEqual(avoided, plain)
        for cell in avoided:
            self.assertNotIn(cell, penalties)

    def test_a_penalty_never_blocks_a_reachable_goal(self) -> None:
        grid = [[True] * 12 for _ in range(12)]
        penalties = {(6, y): 12.0 for y in range(12)}
        path = route_on_grid(grid, (2, 6), (10, 6), penalty=penalties)
        self.assertIsNotNone(path)
        self.assertEqual(path[-1], (10, 6))
        self.assertTrue(any(cell in penalties for cell in path))

    def assert_avoids_mob(self, gui, mob_at) -> None:
        mob_gx, mob_gy = grid_point_of(mob_at)
        for gx, gy in gui._waypoints:
            self.assertGreater(
                math.hypot(gx + 0.5 - mob_gx, gy + 0.5 - mob_gy),
                MOB_AVOID_RADIUS_CELLS,
            )

    def test_avoid_mobs_on_routes_around_a_mob(self) -> None:
        gui = make_gui(make_mask())
        gui._avoid_mobs = FakeVar(True)
        start = world_point(2, 10)
        goal = world_point(17, 10)
        mob_at = world_point(10, 10)
        mob = {"id": 5, "type": "mob:1", "x": mob_at[0], "y": mob_at[1]}
        gui._update_resource_path(snapshot(goal, start, mobs=[mob]))
        self.assertTrue(gui._waypoints)
        self.assertFalse(gui._path_unreachable)
        self.assertIsNone(gui._status_override)
        self.assertNotIn(cell_of(mob_at), gui._waypoints)
        self.assert_avoids_mob(gui, mob_at)

    def test_avoid_mobs_off_keeps_the_straight_route(self) -> None:
        gui = make_gui(make_mask())
        start = world_point(2, 10)
        goal = world_point(17, 10)
        mob_at = world_point(10, 10)
        mob = {"id": 5, "type": "mob:1", "x": mob_at[0], "y": mob_at[1]}
        gui._update_resource_path(snapshot(goal, start, mobs=[mob]))
        self.assertIn(cell_of(mob_at), gui._waypoints)

    def test_a_mob_on_the_route_makes_the_route_change(self) -> None:
        gui = make_gui(make_mask())
        gui._avoid_mobs = FakeVar(True)
        start = world_point(2, 10)
        goal = world_point(17, 10)
        far_at = world_point(10, 2)
        far_mob = {"id": 5, "type": "mob:1", "x": far_at[0], "y": far_at[1]}
        gui._update_resource_path(snapshot(goal, start, mobs=[far_mob]))
        self.assertIn(cell_of(goal), gui._waypoints)
        before = list(gui._waypoints)
        # The mob moves onto the straight route: the route goes around it.
        near_at = world_point(10, 10)
        near_mob = {"id": 5, "type": "mob:1", "x": near_at[0], "y": near_at[1]}
        gui._route_mob_repath_at = 0.0
        gui._update_resource_path(snapshot(goal, start, mobs=[near_mob]))
        self.assertNotEqual(gui._waypoints, before)
        self.assertNotIn(cell_of(near_at), gui._waypoints)
        self.assert_avoids_mob(gui, near_at)


if __name__ == "__main__":
    unittest.main()

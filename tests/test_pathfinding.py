"""Headless tests for goal snapping in the A* pathfinder."""

import unittest

from ass_radar.relay.pathfinding import astar_path


def open_grid(width: int, height: int) -> list[list[bool]]:
    return [[True] * width for _ in range(height)]


class GoalSnapTests(unittest.TestCase):
    def test_walkable_goal_keeps_the_exact_end_cell(self) -> None:
        grid = open_grid(20, 20)
        path = astar_path(grid, start=(2.0, 2.0), goal=(10.0, 10.0))
        self.assertTrue(path)
        self.assertEqual(path[-1], (10, 10))

    def test_goal_deep_inside_the_mask_is_pushed_out(self) -> None:
        grid = open_grid(60, 60)
        for y in range(10, 50):
            for x in range(10, 50):
                grid[y][x] = False
        path = astar_path(grid, start=(2.0, 2.0), goal=(30.0, 30.0))
        self.assertTrue(path)
        end_x, end_y = path[-1]
        self.assertTrue(grid[end_y][end_x])
        self.assertFalse(10 <= end_x < 50 and 10 <= end_y < 50)

    def test_goal_in_a_separate_pocket_stops_at_the_wall(self) -> None:
        grid = open_grid(60, 60)
        for y in range(60):
            grid[y][30] = False
        path = astar_path(grid, start=(5.0, 30.0), goal=(45.0, 30.0))
        self.assertTrue(path)
        end_x, end_y = path[-1]
        self.assertEqual(end_y, 30)
        self.assertLess(end_x, 30)
        self.assertLessEqual(abs(end_x - 45), 40)

    def test_far_side_of_the_map_is_still_unreachable(self) -> None:
        grid = open_grid(120, 120)
        for y in range(120):
            grid[y][30] = False
        path = astar_path(grid, start=(5.0, 60.0), goal=(110.0, 60.0))
        self.assertEqual(path, [])

    def test_empty_grid_returns_no_path(self) -> None:
        self.assertEqual(astar_path([], start=(0.0, 0.0), goal=(1.0, 1.0)), [])


if __name__ == "__main__":
    unittest.main()

import unittest

from ass_radar.relay.gamepad import STICK_MAX, directions_to_stick


class DirectionsToStickTests(unittest.TestCase):
    def test_world_directions_rotate_to_screen_aligned_stick_axes(self) -> None:
        diagonal = round(STICK_MAX / 2**0.5)
        self.assertEqual(directions_to_stick(["right"]), (diagonal, -diagonal))
        self.assertEqual(directions_to_stick(["up"]), (-diagonal, -diagonal))
        self.assertEqual(directions_to_stick(["left"]), (-diagonal, diagonal))
        self.assertEqual(directions_to_stick(["down"]), (diagonal, diagonal))

    def test_combined_directions_are_normalized_and_empty_releases(self) -> None:
        diagonal = directions_to_stick(["right", "down"])
        self.assertEqual(diagonal, (STICK_MAX, 0))
        self.assertEqual(directions_to_stick([]), (0, 0))


if __name__ == "__main__":
    unittest.main()

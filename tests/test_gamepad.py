import unittest
from unittest import mock

from ass_radar.relay.gamepad import (
    LEFT_TRIGGER_HOLD_SECONDS,
    STICK_MAX,
    VirtualXboxGamepad,
    directions_to_stick,
)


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


class LeftTriggerHoldTests(unittest.TestCase):
    def test_press_holds_the_left_trigger_at_full_for_half_a_second(self) -> None:
        pad = VirtualXboxGamepad.__new__(VirtualXboxGamepad)
        sent: list[int] = []
        pad.set_left_trigger = sent.append  # type: ignore[method-assign]
        with mock.patch("ass_radar.relay.gamepad.time.sleep") as sleep:
            pad.press_left_trigger()
        sleep.assert_called_once_with(LEFT_TRIGGER_HOLD_SECONDS)
        self.assertEqual(LEFT_TRIGGER_HOLD_SECONDS, 0.5)
        self.assertEqual(sent, [255, 0])

    def test_press_releases_the_trigger_if_the_hold_is_interrupted(self) -> None:
        pad = VirtualXboxGamepad.__new__(VirtualXboxGamepad)
        sent: list[int] = []
        pad.set_left_trigger = sent.append  # type: ignore[method-assign]
        with mock.patch("ass_radar.relay.gamepad.time.sleep", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                pad.press_left_trigger()
        self.assertEqual(sent, [255, 0])


if __name__ == "__main__":
    unittest.main()

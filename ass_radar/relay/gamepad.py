"""Optional virtual Xbox controller output for resource navigation."""

from __future__ import annotations

import math
import time
from collections.abc import Iterable

from ass_radar.relay.map_alignment import DRAW_IMAGE_MAP_ROTATION_RAD

STICK_MAX = 32767
LEFT_TRIGGER_HOLD_SECONDS = 0.5


def directions_to_stick(directions: Iterable[str], speed: float = 1.0) -> tuple[int, int]:
    """Rotate world-axis directions into the map's screen-aligned stick axes.

    ``speed`` scales the stick magnitude (``0.0``-``1.0``) so the last approach
    to a target can be slow and precise.
    """
    directions = set(directions)
    world_dx = int("right" in directions) - int("left" in directions)
    world_dy = int("down" in directions) - int("up" in directions)
    cos_rotation = math.cos(DRAW_IMAGE_MAP_ROTATION_RAD)
    sin_rotation = math.sin(DRAW_IMAGE_MAP_ROTATION_RAD)
    stick_x = world_dx * cos_rotation - world_dy * sin_rotation
    stick_y = world_dx * sin_rotation + world_dy * cos_rotation
    magnitude = math.hypot(stick_x, stick_y)
    if magnitude == 0:
        return (0, 0)
    scale = STICK_MAX * max(0.0, min(1.0, float(speed)))
    return (
        round(stick_x / magnitude * scale),
        round(stick_y / magnitude * scale),
    )


class VirtualXboxGamepad:
    """Send left-stick movement and button presses through a ViGEm Xbox 360 pad."""

    def __init__(self) -> None:
        self._buttons: dict[str, object] = {}
        try:
            import vgamepad as vg
        except ImportError as exc:
            raise RuntimeError(
                'Install the optional dependency with `pip install -e ".[gamepad-windows]"`.'
            ) from exc
        self._vgamepad = vg
        self._buttons = {
            "a": vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
            "b": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
            "x": vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
            "y": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
            "dpad_up": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP,
            "dpad_down": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
            "dpad_left": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT,
            "dpad_right": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT,
            "left_shoulder": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
            "right_shoulder": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
            "left_thumb": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB,
            "right_thumb": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_THUMB,
        }

        try:
            self._gamepad = vg.VX360Gamepad()
        except (OSError, RuntimeError) as exc:
            raise RuntimeError(
                "Could not create the virtual Xbox controller. Install or repair the ViGEmBus driver."
            ) from exc

        self.wake()

    def wake(self) -> None:
        """Send one short stick input so the game enumerates the new pad.

        Many games only see a controller after its first input report, so the
        first stick direction after creation is dropped. A small nudge at
        creation time makes the pad usable at once.
        """
        self.set_directions(["right"], speed=0.05)
        time.sleep(0.05)
        self.release()

    def set_directions(self, directions: Iterable[str], *, speed: float = 1.0) -> None:
        x_value, y_value = directions_to_stick(directions, speed=speed)
        self._gamepad.left_joystick(x_value=x_value, y_value=y_value)
        self._gamepad.update()

    def release(self) -> None:
        self.set_directions(())

    def press_button(self, name: str) -> None:
        """Press and hold a named button until ``release_button``."""
        self._gamepad.press_button(button=self._button(name))
        self._gamepad.update()

    def release_button(self, name: str) -> None:
        """Release a named button."""
        self._gamepad.release_button(button=self._button(name))
        self._gamepad.update()

    def tap_button(self, name: str) -> None:
        """Press a named button for a short moment."""
        self.press_button(name)
        try:
            time.sleep(0.15)
        finally:
            self.release_button(name)

    def set_left_trigger(self, value: int) -> None:
        """Set the left trigger, from ``0`` (released) to ``255`` (full)."""
        value = max(0, min(255, int(value)))
        self._gamepad.left_trigger(value=value)
        self._gamepad.update()

    def press_right_bumper(self) -> None:
        self.tap_button("right_shoulder")

    def press_left_trigger(self) -> None:
        """Hold the left trigger at full for ``LEFT_TRIGGER_HOLD_SECONDS``."""
        self.set_left_trigger(255)
        try:
            time.sleep(LEFT_TRIGGER_HOLD_SECONDS)
        finally:
            self.set_left_trigger(0)

    def tap_left_thumb(self) -> None:
        self.tap_button("left_thumb")

    def _button(self, name: str) -> object:
        button = self._buttons.get(name)
        if button is None:
            raise ValueError(f"Unknown gamepad button: {name}")
        return button

    def close(self) -> None:
        self._gamepad.reset()
        self._gamepad.update()

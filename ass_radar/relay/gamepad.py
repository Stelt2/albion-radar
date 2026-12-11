"""Optional virtual Xbox controller output for resource navigation."""

from __future__ import annotations

import math
import time
from collections.abc import Iterable

from ass_radar.relay.map_alignment import DRAW_IMAGE_MAP_ROTATION_RAD

STICK_MAX = 32767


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
    """Send left-stick movement through a ViGEm-backed virtual Xbox 360 pad."""

    def __init__(self) -> None:
        try:
            import vgamepad as vg
        except ImportError as exc:
            raise RuntimeError(
                'Install the optional dependency with `pip install -e ".[gamepad-windows]"`.'
            ) from exc
        self._vgamepad = vg

        try:
            self._gamepad = vg.VX360Gamepad()
        except (OSError, RuntimeError) as exc:
            raise RuntimeError(
                "Could not create the virtual Xbox controller. Install or repair the ViGEmBus driver."
            ) from exc

    def set_directions(self, directions: Iterable[str], *, speed: float = 1.0) -> None:
        x_value, y_value = directions_to_stick(directions, speed=speed)
        self._gamepad.left_joystick(x_value=x_value, y_value=y_value)
        self._gamepad.update()

    def release(self) -> None:
        self.set_directions(())

    def press_right_bumper(self) -> None:
        self._tap_button(self._vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER)

    def tap_left_thumb(self) -> None:
        self._tap_button(self._vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB)

    def _tap_button(self, button: object) -> None:
        self._gamepad.press_button(button=button)
        try:
            self._gamepad.update()
            time.sleep(0.15)
        finally:
            self._gamepad.release_button(button=button)
            self._gamepad.update()

    def close(self) -> None:
        self._gamepad.reset()
        self._gamepad.update()

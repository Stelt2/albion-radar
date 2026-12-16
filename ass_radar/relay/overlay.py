"""Always-on-top radar overlay for full screen play.

The overlay is a small window that repeats the radar map and one alert line, so
the game stays visible behind it. It draws the same picture as the main window:
the same map image, the same height mask and the same ``DrawImageMap``
transform, rendered by the same code in :mod:`ass_radar.relay.map_alignment`.

The caller builds a plain :class:`OverlayState` on each update and passes it to
:meth:`RadarOverlay.update_state`. The window does not read the main window. It
paints on a timer of ``OVERLAY_TICK_MS`` (about 10 frames per second), so a
burst of updates costs one redraw and cannot slow the main app.

The size, the place, the opacity and the on/off state are saved in the app
settings under the ``overlay`` key, and restored at start.
"""

from __future__ import annotations

import math
import tkinter as tk
from dataclasses import dataclass, replace
from tkinter import ttk
from typing import Any, Callable

from PIL import ImageTk

from ass_radar.relay.map_alignment import (
    DEFAULT_ZONE_BOUNDS,
    MAP_BG_HEX,
    DrawImageMapTransform,
    ZoneBounds,
)
from ass_radar.relay.ui_theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BORDER,
    BORDER_SOFT,
    DANGER,
    FONT_TINY,
    FONT_UI,
    FIELD_BG,
    RADIUS_MD,
    RADIUS_SM,
    RADIUS_XS,
    TEXT,
    TEXT_DIM,
    TEXT_FAINT,
    WARNING,
    RoundedField,
    ValueSlider,
    blend_hex,
    checkbox_icons,
)

# Saved under this key in ``~/.ass_radar/settings.json``.
OVERLAY_SETTINGS_KEY = "overlay"
OVERLAY_SIZES = ("small", "medium", "large")
OVERLAY_SIZE_LABELS = {"small": "Small", "medium": "Medium", "large": "Large"}
# Window size in pixels. The map keeps the main window zoom, so a small window
# shows the middle of the same picture on the same scale.
OVERLAY_SIZE_PIXELS = {
    "small": (220, 190),
    "medium": (300, 250),
    "large": (420, 340),
}
DEFAULT_OVERLAY_SIZE = "medium"
DEFAULT_OVERLAY_ENABLED = False
DEFAULT_OVERLAY_OPACITY = 85
# A very low alpha makes the window hard to find again, so the limit stops at 30.
OVERLAY_OPACITY_MIN = 30
OVERLAY_OPACITY_MAX = 100
# About 10 frames per second: the overlay redraws on this timer, not on every
# state change.
OVERLAY_TICK_MS = 100
OVERLAY_ALERT_MAX_CHARS = 34
OVERLAY_SCREEN_MARGIN = 12
OVERLAY_NOTE = "The overlay needs the game in windowed or borderless mode."

ALERT_KINDS = ("player", "rare", "attack")
ALERT_LABELS = {"player": "PLAYER", "rare": "RARE", "attack": "ATTACK"}
ALERT_COLORS = {"player": DANGER, "rare": WARNING, "attack": DANGER}

# Marker colours match ``gui.COLOR_*`` and the LEGEND section, so the overlay
# and the map show the same colours.
COLOR_PLAYER = "#FB7185"
COLOR_MOB = "#FDBA74"
COLOR_RESOURCE = "#C084FC"
MARKER_RADIUS = 4
# The route line, exactly as the main map draws it: a dark 6 px line with a
# dashed 2 px accent line on top. Both windows call ``draw_route_line``.
ROUTE_SHADOW = "#3B0A46"
ROUTE_WIDTH = 6
ROUTE_CORE_WIDTH = 2
ROUTE_DASH = (8, 6)
OFF_SCREEN_MARGIN = 24
ALERT_STRIP_HEIGHT = 26
CLOSE_BUTTON_SIDE = 18


def normalize_overlay_size(value: Any) -> str:
    """Return a known size name, or the default for a bad value."""
    if isinstance(value, str):
        name = value.strip().lower()
        if name in OVERLAY_SIZES:
            return name
    return DEFAULT_OVERLAY_SIZE


def overlay_size_pixels(size: Any) -> tuple[int, int]:
    """Return the window width and height for a size name."""
    return OVERLAY_SIZE_PIXELS[normalize_overlay_size(size)]


def clamp_overlay_opacity(value: Any) -> int:
    """Return a whole opacity from 30 to 100, or the default for a bad value."""
    if isinstance(value, bool):
        return DEFAULT_OVERLAY_OPACITY
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_OVERLAY_OPACITY
    if not math.isfinite(number):
        return DEFAULT_OVERLAY_OPACITY
    return max(OVERLAY_OPACITY_MIN, min(OVERLAY_OPACITY_MAX, int(round(number))))


def clamp_overlay_position(
    x: Any,
    y: Any,
    width: int,
    height: int,
    screen_width: int,
    screen_height: int,
) -> tuple[int, int] | None:
    """Return a place that keeps the whole window on screen, or ``None``.

    ``None`` means "no usable saved place", so the caller uses the default.
    """
    if isinstance(x, bool) or isinstance(y, bool):
        return None
    try:
        left = float(x)
        top = float(y)
        screen_w = int(screen_width)
        screen_h = int(screen_height)
        window_w = int(width)
        window_h = int(height)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(left) and math.isfinite(top)):
        return None
    if screen_w <= 0 or screen_h <= 0 or window_w <= 0 or window_h <= 0:
        return None
    margin = OVERLAY_SCREEN_MARGIN
    max_x = max(margin, screen_w - window_w - margin)
    max_y = max(margin, screen_h - window_h - margin)
    return (
        int(max(margin, min(max_x, round(left)))),
        int(max(margin, min(max_y, round(top)))),
    )


def default_overlay_position(
    width: int, height: int, screen_width: int, screen_height: int
) -> tuple[int, int]:
    """Return the first place of the overlay: near the top right corner."""
    x = max(OVERLAY_SCREEN_MARGIN, int(screen_width) - int(width) - 2 * OVERLAY_SCREEN_MARGIN)
    y = 2 * OVERLAY_SCREEN_MARGIN
    return x, y


def apply_overlay_opacity(window: Any, percent: Any) -> bool:
    """Set the window alpha, and say whether the platform allowed it."""
    try:
        window.attributes("-alpha", clamp_overlay_opacity(percent) / 100.0)
    except (tk.TclError, AttributeError, TypeError):
        return False
    return True


def place_overlay_window(
    window: Any,
    settings: "OverlaySettings",
    width: int,
    height: int,
) -> tuple[int, int] | None:
    """Move and size the window from the saved place, and return that place."""
    try:
        screen_w = int(window.winfo_screenwidth())
        screen_h = int(window.winfo_screenheight())
    except (tk.TclError, AttributeError, TypeError):
        screen_w = screen_h = 0
    place = clamp_overlay_position(settings.x, settings.y, width, height, screen_w, screen_h)
    if place is None and screen_w > 0 and screen_h > 0:
        place = default_overlay_position(width, height, screen_w, screen_h)
    geometry = f"{int(width)}x{int(height)}"
    if place is not None:
        geometry = f"{geometry}+{place[0]}+{place[1]}"
    try:
        window.geometry(geometry)
    except (tk.TclError, AttributeError):
        return place
    return place


@dataclass(frozen=True)
class OverlaySettings:
    """Saved overlay values: the switch, the size, the opacity and the place."""

    enabled: bool = DEFAULT_OVERLAY_ENABLED
    size: str = DEFAULT_OVERLAY_SIZE
    opacity: int = DEFAULT_OVERLAY_OPACITY
    x: int | None = None
    y: int | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return the values in the shape the settings file keeps."""
        return {
            "enabled": bool(self.enabled),
            "size": normalize_overlay_size(self.size),
            "opacity": clamp_overlay_opacity(self.opacity),
            "x": self.x if isinstance(self.x, int) and not isinstance(self.x, bool) else None,
            "y": self.y if isinstance(self.y, int) and not isinstance(self.y, bool) else None,
        }

    def with_values(self, **changes: Any) -> "OverlaySettings":
        """Return a copy with some fields changed."""
        return replace(self, **changes)


def _setting_entry(data: Any) -> dict[str, Any]:
    """Return the overlay part of a settings dict, or an empty dict."""
    if not isinstance(data, dict):
        return {}
    entry = data.get(OVERLAY_SETTINGS_KEY)
    if isinstance(entry, dict):
        return entry
    # The caller may also pass the overlay dict itself.
    if any(key in data for key in ("enabled", "size", "opacity", "x", "y")):
        return data
    return {}


def _whole_number(value: Any) -> int | None:
    """Return a whole number, or ``None`` for a bad value."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return int(round(number))


def overlay_settings(data: Any) -> OverlaySettings:
    """Return the saved overlay values, with safe values for a bad entry."""
    entry = _setting_entry(data)
    enabled = entry.get("enabled")
    return OverlaySettings(
        enabled=enabled if isinstance(enabled, bool) else DEFAULT_OVERLAY_ENABLED,
        size=normalize_overlay_size(entry.get("size")),
        opacity=clamp_overlay_opacity(entry.get("opacity")),
        x=_whole_number(entry.get("x")),
        y=_whole_number(entry.get("y")),
    )


@dataclass(frozen=True)
class OverlayAlert:
    """One alert line for the overlay, with the time it became new."""

    kind: str = "player"
    text: str = ""
    at: float = 0.0


@dataclass(frozen=True)
class OverlayState:
    """Plain data the overlay draws. The caller builds it on each update."""

    bounds: ZoneBounds = DEFAULT_ZONE_BOUNDS
    zone_id: str = ""
    image: Any = None
    mask_overlay: Any = None
    show_map: bool = True
    show_mask: bool = True
    zoom: float = 1.0
    hx: float = 0.0
    hy: float = 0.0
    local_player: tuple[float, float] | None = None
    under_attack: bool = False
    players: tuple[tuple[float, float], ...] = ()
    mobs: tuple[tuple[float, float], ...] = ()
    resources: tuple[tuple[float, float], ...] = ()
    # The route line in world units, the player first. Empty means no route.
    route: tuple[tuple[float, float], ...] = ()
    alerts: tuple[OverlayAlert, ...] = ()


def world_points(items: Any) -> tuple[tuple[float, float], ...]:
    """Return the ``(x, y)`` of each radar item, and skip items without both."""
    points: list[tuple[float, float]] = []
    for item in items or ():
        try:
            x = float(item.get("x"))
            y = float(item.get("y"))
        except (AttributeError, TypeError, ValueError):
            continue
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        points.append((x, y))
    return tuple(points)


def _clip_text(text: str, limit: int = OVERLAY_ALERT_MAX_CHARS) -> str:
    """Shorten the text to the width of one overlay line."""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def pick_alert(alerts: Any) -> OverlayAlert | None:
    """Return the newest alert that has text, or ``None``."""
    best: OverlayAlert | None = None
    for alert in alerts or ():
        text = alert.text if isinstance(alert.text, str) else ""
        text = text.strip()
        if not text:
            continue
        if best is None or float(alert.at) >= float(best.at):
            best = OverlayAlert(kind=alert.kind, text=text, at=float(alert.at))
    return best


def alert_line(alert: OverlayAlert | None) -> str:
    """Return the short line the overlay shows for one alert."""
    if alert is None:
        return ""
    label = ALERT_LABELS.get(alert.kind, "")
    line = f"{label} · {alert.text}" if label else alert.text
    return _clip_text(line)


def alert_color(alert: OverlayAlert | None) -> str:
    """Return the theme colour of an alert, or the faint text colour."""
    if alert is None:
        return TEXT_FAINT
    return ALERT_COLORS.get(alert.kind, TEXT)


def overlay_transform(state: OverlayState, width: int, height: int) -> DrawImageMapTransform:
    """Return the map transform for one overlay frame."""
    return DrawImageMapTransform(
        bounds=state.bounds,
        viewport_width=width,
        viewport_height=height,
        zoom=state.zoom,
        hx=state.hx,
        hy=state.hy,
    )


def background_key(state: OverlayState, width: int, height: int) -> tuple[Any, ...]:
    """Return a key that changes only when the map picture must render again."""
    return (
        state.zone_id,
        state.image is not None,
        state.mask_overlay is not None,
        state.show_map,
        state.show_mask,
        round(float(state.hx), 3),
        round(float(state.hy), 3),
        round(float(state.zoom), 4),
        int(width),
        int(height),
    )


def render_background(state: OverlayState, width: int, height: int) -> Any:
    """Render the map picture with the same code the main window uses."""
    image = state.image if state.show_map else None
    overlay = state.mask_overlay if state.show_mask else None
    if image is None and overlay is None:
        return None
    return overlay_transform(state, width, height).render_map_with_overlay(
        image,
        overlay,
        show_map=state.show_map,
        show_overlay=state.show_mask,
    )


def close_box(width: int) -> tuple[int, int, int, int]:
    """Return the box of the close button in the top right corner."""
    right = max(CLOSE_BUTTON_SIDE + 4, int(width) - 6)
    return (right - CLOSE_BUTTON_SIDE, 6, right, 6 + CLOSE_BUTTON_SIDE)


def _rounded_rect_points(
    x1: float, y1: float, x2: float, y2: float, radius: int, steps: int = 4
) -> list[float]:
    """Return polygon points for a rounded rectangle on a Tk canvas."""
    r = max(0, min(int(radius), int((x2 - x1) / 2), int((y2 - y1) / 2)))
    points: list[float] = []
    corners = (
        (x2 - r, y1 + r, -90),
        (x2 - r, y2 - r, 0),
        (x1 + r, y2 - r, 90),
        (x1 + r, y1 + r, 180),
    )
    for cx, cy, start in corners:
        for index in range(steps + 1):
            angle = math.radians(start + 90 * index / steps)
            points.extend((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def draw_route_line(
    canvas: Any, transform: DrawImageMapTransform, points: Any
) -> bool:
    """Draw the route line on ``canvas``, and say whether a line was drawn.

    The main map and the overlay both use this call, so the colour, the width
    and the dash can never differ. Two points are the shortest line.
    """
    coords: list[float] = []
    for wx, wy in points or ():
        sx, sy = transform.world_to_screen(float(wx), float(wy))
        coords.extend((sx, sy))
    if len(coords) < 4:
        return False
    canvas.create_line(
        *coords,
        fill=ROUTE_SHADOW,
        width=ROUTE_WIDTH,
        capstyle=tk.ROUND,
        joinstyle=tk.ROUND,
    )
    canvas.create_line(
        *coords,
        fill=ACCENT,
        width=ROUTE_CORE_WIDTH,
        dash=ROUTE_DASH,
        capstyle=tk.ROUND,
    )
    return True


def draw_marker(canvas: Any, sx: float, sy: float, *, color: str, shape: str) -> None:
    """Draw one small marker, in the shape and colour of the main map."""
    r = MARKER_RADIUS
    edge = blend_hex(color, "#FFFFFF", 0.3)
    canvas.create_oval(
        sx - r - 1, sy - r - 1, sx + r + 1, sy + r + 1, fill="#0A080D", outline=""
    )
    if shape == "square":
        canvas.create_rectangle(
            sx - r + 1, sy - r + 1, sx + r - 1, sy + r - 1, fill=color, outline=edge
        )
    elif shape == "diamond":
        canvas.create_polygon(
            sx, sy - r, sx + r - 1, sy, sx, sy + r, sx - r + 1, sy, fill=color, outline=edge
        )
    elif shape == "triangle":
        canvas.create_polygon(
            sx, sy - r, sx + r - 1, sy + r - 1, sx - r + 1, sy + r - 1,
            fill=color,
            outline=edge,
        )
    else:
        canvas.create_oval(
            sx - r + 1, sy - r + 1, sx + r - 1, sy + r - 1, fill=color, outline=edge
        )


def draw_overlay(
    canvas: Any,
    state: OverlayState,
    width: int,
    height: int,
    *,
    background: Any = None,
) -> str:
    """Draw one overlay frame on ``canvas`` and return the alert line shown.

    ``background`` is the prepared map photo. A fake canvas can take ``None``.
    """
    width = max(int(width), 2)
    height = max(int(height), 2)
    canvas.delete("all")
    try:
        canvas.configure(bg=MAP_BG_HEX)
    except (tk.TclError, AttributeError):
        pass

    transform = overlay_transform(state, width, height)
    if background is not None:
        canvas.create_image(0, 0, image=background, anchor=tk.NW)

    bounds = transform.bounds
    corners = [
        transform.world_to_screen(bounds.min_x, bounds.min_y),
        transform.world_to_screen(bounds.max_x, bounds.min_y),
        transform.world_to_screen(bounds.max_x, bounds.max_y),
        transform.world_to_screen(bounds.min_x, bounds.max_y),
    ]
    canvas.create_polygon(
        *[coord for point in corners for coord in point], fill="", outline="#2A2830"
    )

    # The route sits above the map and under the markers, as on the main map.
    draw_route_line(canvas, transform, state.route)

    for points, color, shape in (
        (state.resources, COLOR_RESOURCE, "square"),
        (state.mobs, COLOR_MOB, "circle"),
        (state.players, COLOR_PLAYER, "circle"),
    ):
        for wx, wy in points or ():
            sx, sy = transform.world_to_screen(float(wx), float(wy))
            if not (
                -OFF_SCREEN_MARGIN <= sx <= width + OFF_SCREEN_MARGIN
                and -OFF_SCREEN_MARGIN <= sy <= height + OFF_SCREEN_MARGIN
            ):
                continue
            draw_marker(canvas, sx, sy, color=color, shape=shape)

    if state.local_player is not None:
        sx, sy = transform.world_to_screen(*state.local_player)
        canvas.create_oval(sx - 7, sy - 7, sx + 7, sy + 7, outline=ACCENT, width=1)
        if state.under_attack:
            canvas.create_oval(sx - 11, sy - 11, sx + 11, sy + 11, outline=DANGER, width=2)
        canvas.create_oval(
            sx - 4, sy - 4, sx + 4, sy + 4, fill=ACCENT, outline=ACCENT_BRIGHT, width=1
        )

    alert = pick_alert(state.alerts)
    line = alert_line(alert) or "no alerts"
    strip_top = height - ALERT_STRIP_HEIGHT - 5
    canvas.create_polygon(
        *_rounded_rect_points(5, strip_top, width - 5, height - 5, RADIUS_SM),
        fill="#0A080D",
        outline=BORDER_SOFT,
    )
    canvas.create_text(
        12,
        strip_top + ALERT_STRIP_HEIGHT / 2,
        text=line,
        fill=alert_color(alert),
        anchor=tk.W,
        font=("Consolas", 9, "bold"),
    )

    x1, y1, x2, y2 = close_box(width)
    canvas.create_polygon(
        *_rounded_rect_points(x1, y1, x2, y2, RADIUS_XS),
        fill="#0A080D",
        outline=BORDER_SOFT,
    )
    canvas.create_text(
        (x1 + x2) / 2,
        (y1 + y2) / 2,
        text="×",
        fill=TEXT_DIM,
        font=("Segoe UI", 10, "bold"),
    )
    return line


class RadarOverlay:
    """Small always-on-top window with the radar map and one alert line.

    The window takes no focus and it is not modal, so the game keeps the
    keyboard. It is borderless where Tk allows, and it has a normal frame where
    Tk refuses ``overrideredirect``.
    """

    def __init__(
        self,
        master: tk.Misc,
        *,
        settings: OverlaySettings | None = None,
        on_close: Callable[[], None] | None = None,
        on_moved: Callable[[int, int], None] | None = None,
        photo_factory: Callable[[Any], Any] | None = None,
        title: str = "ASS RADAR overlay",
    ) -> None:
        self._settings = settings if settings is not None else OverlaySettings()
        self._on_close = on_close
        self._on_moved = on_moved
        self._photo_factory = photo_factory
        self._state: OverlayState | None = None
        self._pending: OverlayState | None = None
        self._bg_key: tuple[Any, ...] | None = None
        self._bg_photo: Any = None
        self._after_id: Any = None
        self._drag_offset: tuple[int, int] | None = None
        self._close_box = (0, 0, 0, 0)
        self._closed = False

        width, height = overlay_size_pixels(self._settings.size)
        self._window = tk.Toplevel(master)
        self._window.title(title)
        self._borderless = self._make_borderless()
        self._set_topmost()
        try:
            self._window.configure(bg=MAP_BG_HEX)
        except tk.TclError:
            pass
        # ``takefocus`` is off and no key is bound, so the game keeps the keys.
        self._canvas = tk.Canvas(
            self._window,
            width=width,
            height=height,
            bg=MAP_BG_HEX,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=False,
        )
        self._canvas.pack(fill=tk.BOTH, expand=True)
        place_overlay_window(self._window, self._settings, width, height)
        self._set_opacity(self._settings.opacity)
        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self._canvas.bind("<Button-3>", lambda _event: self.close())
        try:
            self._window.protocol("WM_DELETE_WINDOW", self.close)
        except tk.TclError:
            pass

    # -- window setup -----------------------------------------------------

    def _make_borderless(self) -> bool:
        """Remove the title bar when Tk allows it."""
        try:
            self._window.overrideredirect(True)
        except (tk.TclError, AttributeError):
            return False
        return True

    def _set_topmost(self) -> bool:
        """Keep the window above the game and other windows."""
        try:
            self._window.attributes("-topmost", True)
        except (tk.TclError, AttributeError):
            return False
        return True

    def _set_opacity(self, percent: Any) -> bool:
        """Apply the opacity and remember the value that was accepted."""
        value = clamp_overlay_opacity(percent)
        self._settings = self._settings.with_values(opacity=value)
        return apply_overlay_opacity(self._window, value)

    def _make_photo(self, image: Any) -> Any:
        """Make a Tk photo, or ``None`` when Tk is not usable."""
        if self._photo_factory is not None:
            return self._photo_factory(image)
        try:
            return ImageTk.PhotoImage(image, master=self._window)
        except (tk.TclError, RuntimeError):
            return None

    # -- public use -------------------------------------------------------

    @property
    def is_open(self) -> bool:
        """Return ``True`` while the window can draw."""
        return not self._closed

    @property
    def window(self) -> tk.Toplevel:
        """Return the Toplevel, for the caller that must place it."""
        return self._window

    def update_state(self, state: OverlayState) -> None:
        """Keep the newest state. The timer draws it, not this call."""
        self._pending = state

    def start(self) -> None:
        """Begin the redraw timer."""
        if self._closed or self._after_id is not None:
            return
        try:
            self._after_id = self._window.after(OVERLAY_TICK_MS, self.tick)
        except tk.TclError:
            self._after_id = None

    def stop(self) -> None:
        """Stop the redraw timer."""
        if self._after_id is None:
            return
        try:
            self._window.after_cancel(self._after_id)
        except (tk.TclError, AttributeError):
            pass
        self._after_id = None

    def tick(self) -> None:
        """Draw one frame when the state changed, then wait for the next frame."""
        self._after_id = None
        if self._closed:
            return
        try:
            if self._pending is not None:
                state = self._pending
                self._pending = None
                self._draw(state)
            self._after_id = self._window.after(OVERLAY_TICK_MS, self.tick)
        except tk.TclError:
            self._after_id = None

    def draw_now(self) -> None:
        """Draw the newest state without waiting for the timer."""
        if self._pending is None:
            return
        state = self._pending
        self._pending = None
        try:
            self._draw(state)
        except tk.TclError:
            return

    def apply_settings(self, settings: OverlaySettings) -> None:
        """Apply a new size, place and opacity, and paint at once."""
        previous_size = self._settings.size
        self._settings = settings.with_values(
            size=normalize_overlay_size(settings.size),
            opacity=clamp_overlay_opacity(settings.opacity),
        )
        width, height = overlay_size_pixels(self._settings.size)
        try:
            self._canvas.configure(width=width, height=height)
        except (tk.TclError, AttributeError):
            return
        if self._settings.size != previous_size:
            self._bg_key = None
            self._bg_photo = None
        place_overlay_window(self._window, self._settings, width, height)
        self._set_opacity(self._settings.opacity)
        if self._state is not None:
            self._pending = self._state
        self.draw_now()

    def settings(self) -> OverlaySettings:
        """Return the live settings, with the place the user moved it to."""
        x, y = self._settings.x, self._settings.y
        try:
            x = int(self._window.winfo_x())
            y = int(self._window.winfo_y())
        except (tk.TclError, AttributeError):
            pass
        return self._settings.with_values(x=x, y=y)

    def close(self) -> None:
        """Stop the timer, destroy the window and tell the caller once."""
        if self._closed:
            return
        self._closed = True
        self.stop()
        try:
            self._window.destroy()
        except tk.TclError:
            pass
        if self._on_close is not None:
            self._on_close()

    # -- drawing ----------------------------------------------------------

    def _size_pixels(self) -> tuple[int, int]:
        return overlay_size_pixels(self._settings.size)

    def _background_photo(self, state: OverlayState, width: int, height: int) -> Any:
        """Return the map photo, and render it only when the picture changes."""
        key = background_key(state, width, height)
        if key != self._bg_key:
            self._bg_key = key
            rendered = render_background(state, width, height)
            self._bg_photo = None if rendered is None else self._make_photo(rendered)
        return self._bg_photo

    def _draw(self, state: OverlayState) -> None:
        width, height = self._size_pixels()
        background = self._background_photo(state, width, height)
        draw_overlay(self._canvas, state, width, height, background=background)
        self._close_box = close_box(width)
        self._state = state

    # -- mouse ------------------------------------------------------------

    def _on_press(self, event: Any) -> None:
        x1, y1, x2, y2 = self._close_box
        if x1 <= event.x <= x2 and y1 <= event.y <= y2:
            self.close()
            return
        try:
            self._drag_offset = (
                int(event.x_root) - int(self._window.winfo_x()),
                int(event.y_root) - int(self._window.winfo_y()),
            )
        except (tk.TclError, AttributeError):
            self._drag_offset = None

    def _on_drag(self, event: Any) -> None:
        if self._drag_offset is None:
            return
        try:
            x = int(event.x_root) - self._drag_offset[0]
            y = int(event.y_root) - self._drag_offset[1]
            self._window.geometry(f"+{x}+{y}")
        except (tk.TclError, AttributeError):
            return

    def _on_release(self, _event: Any) -> None:
        if self._drag_offset is None:
            return
        self._drag_offset = None
        if self._on_moved is None:
            return
        try:
            self._on_moved(int(self._window.winfo_x()), int(self._window.winfo_y()))
        except (tk.TclError, AttributeError):
            return


def build_overlay_controls(
    parent: tk.Misc,
    *,
    enabled_variable: tk.BooleanVar,
    size_variable: tk.StringVar,
    opacity_variable: tk.DoubleVar,
    command: Callable[[], None],
) -> tk.Checkbutton:
    """Build the OVERLAY settings controls in the style of the other sections.

    ``parent`` is the body of a rail section. The controls are the on/off
    switch, the size choice, the opacity slider and the windowed-mode note.
    """
    background = getattr(parent, "surface_fill", None) or str(parent.cget("bg"))

    off_image, on_image = checkbox_icons(
        parent, size=14, radius=RADIUS_XS, gap=8, checked=True, fill=FIELD_BG
    )
    checkbox = tk.Checkbutton(
        parent,
        text="Floating overlay",
        variable=enabled_variable,
        command=command,
        image=off_image,
        selectimage=on_image,
        indicatoron=False,
        compound="left",
        bd=0,
        highlightthickness=0,
        bg=background,
        activebackground=background,
        fg=TEXT,
        activeforeground=ACCENT_BRIGHT,
        selectcolor=background,
        font=FONT_UI,
        anchor="w",
        padx=0,
        pady=2,
        cursor="hand2",
    )
    checkbox.off_image = off_image  # type: ignore[attr-defined]
    checkbox.on_image = on_image  # type: ignore[attr-defined]
    checkbox.pack(anchor="w")

    size_row = tk.Frame(parent, bg=background)
    size_row.pack(fill=tk.X, pady=(9, 0))
    tk.Label(
        size_row, text="Size", bg=background, fg=TEXT_DIM, font=FONT_TINY
    ).pack(side=tk.LEFT)
    size_field = RoundedField(size_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
    size_field.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(10, 0))
    size_combo = ttk.Combobox(
        size_field.body,
        textvariable=size_variable,
        values=[OVERLAY_SIZE_LABELS[name] for name in OVERLAY_SIZES],
        state="readonly",
        style="Dark.TCombobox",
        font=FONT_UI,
    )
    size_combo.pack(fill=tk.BOTH, expand=True)
    size_combo.bind("<<ComboboxSelected>>", lambda _event: command())
    size_combo.bind(
        "<FocusIn>", lambda _event: size_field.configure(highlightbackground=ACCENT)
    )
    size_combo.bind(
        "<FocusOut>", lambda _event: size_field.configure(highlightbackground=BORDER)
    )

    opacity_row = tk.Frame(parent, bg=background)
    opacity_row.pack(fill=tk.X, pady=(10, 0))
    tk.Label(
        opacity_row, text="Opacity", bg=background, fg=TEXT_DIM, font=FONT_TINY
    ).pack(side=tk.LEFT)
    ValueSlider(
        opacity_row,
        variable=opacity_variable,
        minimum=float(OVERLAY_OPACITY_MIN),
        maximum=float(OVERLAY_OPACITY_MAX),
        command=command,
    ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(12, 8))
    opacity_label = tk.Label(
        opacity_row,
        text=_opacity_text(opacity_variable.get()),
        width=5,
        anchor="e",
        bg=background,
        fg=TEXT_DIM,
        font=FONT_TINY,
    )
    opacity_label.pack(side=tk.LEFT)

    def _on_opacity_written(*_args: Any) -> None:
        try:
            opacity_label.configure(text=_opacity_text(opacity_variable.get()))
        except tk.TclError:
            return

    opacity_variable.trace_add("write", _on_opacity_written)

    note = tk.Label(
        parent,
        text=OVERLAY_NOTE,
        bg=background,
        fg=TEXT_FAINT,
        font=FONT_TINY,
        wraplength=250,
        justify=tk.LEFT,
    )
    note.pack(anchor="w", pady=(9, 0))
    return checkbox


def _opacity_text(value: Any) -> str:
    """Return the opacity percent text for the label by the slider."""
    return f"{clamp_overlay_opacity(value)}%"

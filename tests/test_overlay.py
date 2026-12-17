"""Headless tests for the always-on-top radar overlay.

These tests do not open a Tk window. They use a fake canvas and a fake window,
so the drawing, the timer and the saved values run on any machine.
"""

import unittest

from ass_radar.relay.overlay import (
    ALERT_LABELS,
    ROUTE_CORE_WIDTH,
    ROUTE_SHADOW,
    ROUTE_WIDTH,
    DEFAULT_OVERLAY_OPACITY,
    DEFAULT_OVERLAY_SIZE,
    OVERLAY_ALERT_MAX_CHARS,
    OVERLAY_OPACITY_MAX,
    OVERLAY_OPACITY_MIN,
    OVERLAY_SCREEN_MARGIN,
    OVERLAY_SETTINGS_KEY,
    OVERLAY_SIZE_PIXELS,
    OVERLAY_SIZES,
    OVERLAY_TICK_MS,
    OverlayAlert,
    OverlaySettings,
    OverlayState,
    RadarOverlay,
    alert_line,
    apply_overlay_opacity,
    background_key,
    clamp_overlay_opacity,
    clamp_overlay_position,
    close_box,
    default_overlay_position,
    draw_route_line,
    normalize_overlay_size,
    overlay_settings,
    overlay_size_pixels,
    overlay_transform,
    pick_alert,
    world_points,
)
from ass_radar.relay.ui_theme import ACCENT


class FakeCanvas:
    """Record what the draw code asks for, so the test can read it back."""

    def __init__(self) -> None:
        self.items: list[tuple] = []
        self.deleted = 0
        self.background = ""

    def delete(self, *_args) -> None:
        self.deleted += 1
        self.items.clear()

    def configure(self, **kwargs) -> None:
        self.background = kwargs.get("bg", self.background)

    config = configure

    def create_image(self, *args, **kwargs) -> int:
        self.items.append(("image", args, kwargs))
        return len(self.items)

    def create_text(self, *args, **kwargs) -> int:
        self.items.append(("text", args, kwargs))
        return len(self.items)

    def create_oval(self, *args, **kwargs) -> int:
        self.items.append(("oval", args, kwargs))
        return len(self.items)

    def create_rectangle(self, *args, **kwargs) -> int:
        self.items.append(("rectangle", args, kwargs))
        return len(self.items)

    def create_polygon(self, *args, **kwargs) -> int:
        self.items.append(("polygon", args, kwargs))
        return len(self.items)

    def create_line(self, *args, **kwargs) -> int:
        self.items.append(("line", args, kwargs))
        return len(self.items)

    def lines(self) -> list[dict]:
        return [item[2] for item in self.items if item[0] == "line"]

    def kinds(self) -> list[str]:
        return [item[0] for item in self.items]

    def texts(self) -> list[str]:
        return [item[2].get("text", "") for item in self.items if item[0] == "text"]

    def count(self, kind: str) -> int:
        return sum(1 for item in self.items if item[0] == kind)


class FakeWindow:
    """Fake Toplevel: records the timer and the attributes that were set."""

    def __init__(self, width: int = 1920, height: int = 1080) -> None:
        self._screen = (width, height)
        self._x = 100
        self._y = 100
        self.after_calls: list[tuple[int, object]] = []
        self.attribute_values: dict = {}
        self.geometry_values: list[str] = []
        self.destroyed = False

    def after(self, delay: int, func) -> str:
        self.after_calls.append((delay, func))
        return f"job-{len(self.after_calls)}"

    def after_cancel(self, _job: str) -> None:
        return None

    def winfo_screenwidth(self) -> int:
        return self._screen[0]

    def winfo_screenheight(self) -> int:
        return self._screen[1]

    def winfo_x(self) -> int:
        return self._x

    def winfo_y(self) -> int:
        return self._y

    def attributes(self, name: str, value=None):
        if value is None:
            return self.attribute_values.get(name)
        self.attribute_values[name] = value
        return None

    def geometry(self, value: str) -> None:
        self.geometry_values.append(value)

    def destroy(self) -> None:
        self.destroyed = True


def make_overlay(**overrides) -> RadarOverlay:
    """Build a ``RadarOverlay`` without ``__init__``, so no window opens."""
    overlay = RadarOverlay.__new__(RadarOverlay)
    overlay._on_close = overrides.get("on_close")
    overlay._on_moved = overrides.get("on_moved")
    overlay._photo_factory = overrides.get("photo_factory", lambda image: "photo")
    overlay._settings = overrides.get("settings", OverlaySettings())
    overlay._state = None
    overlay._pending = None
    overlay._bg_key = None
    overlay._bg_photo = None
    overlay._after_id = None
    overlay._drag_offset = None
    overlay._close_box = (0, 0, 0, 0)
    overlay._closed = False
    overlay._borderless = True
    overlay._window = overrides.get("window", FakeWindow())
    overlay._canvas = overrides.get("canvas", FakeCanvas())
    return overlay


class OverlaySizeTests(unittest.TestCase):
    def test_size_names_fall_back_to_medium(self) -> None:
        self.assertEqual(normalize_overlay_size("Large"), "large")
        self.assertEqual(normalize_overlay_size(" SMALL "), "small")
        self.assertEqual(normalize_overlay_size(None), DEFAULT_OVERLAY_SIZE)
        self.assertEqual(normalize_overlay_size("huge"), DEFAULT_OVERLAY_SIZE)
        self.assertEqual(normalize_overlay_size(3), DEFAULT_OVERLAY_SIZE)

    def test_every_size_has_a_pixel_size(self) -> None:
        for name in OVERLAY_SIZES:
            self.assertIn(name, OVERLAY_SIZE_PIXELS)
            width, height = overlay_size_pixels(name)
            self.assertGreater(width, 0)
            self.assertGreater(height, 0)

    def test_a_bad_size_name_still_gives_a_pixel_size(self) -> None:
        self.assertEqual(
            overlay_size_pixels("huge"), OVERLAY_SIZE_PIXELS[DEFAULT_OVERLAY_SIZE]
        )


class OverlayOpacityTests(unittest.TestCase):
    def test_opacity_is_limited_to_the_allowed_range(self) -> None:
        self.assertEqual(clamp_overlay_opacity(0), OVERLAY_OPACITY_MIN)
        self.assertEqual(clamp_overlay_opacity(-50), OVERLAY_OPACITY_MIN)
        self.assertEqual(clamp_overlay_opacity(500), OVERLAY_OPACITY_MAX)
        self.assertEqual(clamp_overlay_opacity(70), 70)
        self.assertEqual(clamp_overlay_opacity("70"), 70)
        self.assertEqual(clamp_overlay_opacity(70.6), 71)

    def test_a_bad_opacity_uses_the_default(self) -> None:
        self.assertEqual(clamp_overlay_opacity(None), DEFAULT_OVERLAY_OPACITY)
        self.assertEqual(clamp_overlay_opacity(True), DEFAULT_OVERLAY_OPACITY)
        self.assertEqual(clamp_overlay_opacity("dark"), DEFAULT_OVERLAY_OPACITY)
        self.assertEqual(
            clamp_overlay_opacity(float("nan")), DEFAULT_OVERLAY_OPACITY
        )

    def test_opacity_is_handed_to_the_window_as_a_fraction(self) -> None:
        window = FakeWindow()
        self.assertTrue(apply_overlay_opacity(window, 60))
        self.assertAlmostEqual(window.attribute_values["-alpha"], 0.6)

    def test_a_window_without_alpha_says_so(self) -> None:
        class NoAlpha:
            def attributes(self, *_args):
                raise AttributeError("no alpha here")

        self.assertFalse(apply_overlay_opacity(NoAlpha(), 60))


class OverlaySettingsTests(unittest.TestCase):
    def test_saved_values_are_restored(self) -> None:
        saved = {
            OVERLAY_SETTINGS_KEY: {
                "enabled": True,
                "size": "large",
                "opacity": 60,
                "x": 40,
                "y": 50,
            }
        }
        settings = overlay_settings(saved)
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.size, "large")
        self.assertEqual(settings.opacity, 60)
        self.assertEqual((settings.x, settings.y), (40, 50))

    def test_the_overlay_dict_alone_is_accepted(self) -> None:
        settings = overlay_settings({"enabled": True, "size": "small"})
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.size, "small")

    def test_missing_or_bad_values_use_the_defaults(self) -> None:
        settings = overlay_settings({})
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.size, DEFAULT_OVERLAY_SIZE)
        self.assertEqual(settings.opacity, DEFAULT_OVERLAY_OPACITY)
        self.assertIsNone(settings.x)
        self.assertIsNone(settings.y)

        bad = overlay_settings(
            {"overlay": {"enabled": "yes", "size": "huge", "opacity": 900, "x": "left"}}
        )
        self.assertFalse(bad.enabled)
        self.assertEqual(bad.size, DEFAULT_OVERLAY_SIZE)
        self.assertEqual(bad.opacity, OVERLAY_OPACITY_MAX)
        self.assertIsNone(bad.x)

    def test_settings_survive_a_save_and_a_load(self) -> None:
        original = OverlaySettings(enabled=True, size="small", opacity=45, x=8, y=9)
        self.assertEqual(overlay_settings({OVERLAY_SETTINGS_KEY: original.as_dict()}), original)

    def test_a_saved_place_is_kept_on_screen(self) -> None:
        self.assertEqual(
            clamp_overlay_position(-400, -400, 300, 250, 1920, 1080),
            (OVERLAY_SCREEN_MARGIN, OVERLAY_SCREEN_MARGIN),
        )
        self.assertEqual(
            clamp_overlay_position(5000, 5000, 300, 250, 1920, 1080),
            (1920 - 300 - OVERLAY_SCREEN_MARGIN, 1080 - 250 - OVERLAY_SCREEN_MARGIN),
        )
        self.assertEqual(clamp_overlay_position(200, 300, 300, 250, 1920, 1080), (200, 300))

    def test_a_missing_place_has_no_value(self) -> None:
        self.assertIsNone(clamp_overlay_position(None, None, 300, 250, 1920, 1080))
        self.assertIsNone(clamp_overlay_position("a", "b", 300, 250, 1920, 1080))
        self.assertIsNone(clamp_overlay_position(float("nan"), 0, 300, 250, 1920, 1080))

    def test_the_first_place_is_the_top_right_corner(self) -> None:
        x, y = default_overlay_position(300, 250, 1920, 1080)
        self.assertEqual(x, 1920 - 300 - 2 * OVERLAY_SCREEN_MARGIN)
        self.assertEqual(y, 2 * OVERLAY_SCREEN_MARGIN)


class OverlayAlertTests(unittest.TestCase):
    def test_the_newest_alert_wins(self) -> None:
        old = OverlayAlert("player", "24 units", 1.0)
        new = OverlayAlert("attack", "T8 log", 2.0)
        self.assertEqual(pick_alert((old, new)), new)
        self.assertEqual(pick_alert((new, old)), new)

    def test_alerts_without_text_are_skipped(self) -> None:
        self.assertIsNone(pick_alert(()))
        self.assertIsNone(pick_alert(None))
        self.assertIsNone(pick_alert((OverlayAlert("player", "   ", 1.0),)))
        found = pick_alert(
            (OverlayAlert("player", "   ", 2.0), OverlayAlert("attack", "hit", 1.0))
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.kind, "attack")

    def test_each_alert_kind_gets_a_short_label(self) -> None:
        for kind, label in ALERT_LABELS.items():
            self.assertEqual(
                alert_line(OverlayAlert(kind, "target", 1.0)), f"{label} · target"
            )

    def test_an_empty_line_has_no_text(self) -> None:
        self.assertEqual(alert_line(None), "")

    def test_a_long_alert_is_shortened(self) -> None:
        line = alert_line(OverlayAlert("player", "x" * 200, 1.0))
        self.assertLessEqual(len(line), OVERLAY_ALERT_MAX_CHARS)
        self.assertTrue(line.endswith("…"))


class OverlayDrawTests(unittest.TestCase):
    def test_a_frame_draws_the_alert_line(self) -> None:
        canvas = FakeCanvas()
        state = OverlayState(
            players=((0.0, 0.0),),
            alerts=(OverlayAlert("player", "24 units", 1.0),),
        )
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(state)
        overlay.draw_now()
        self.assertEqual(overlay._canvas.deleted, 1)
        self.assertIn("PLAYER · 24 units", canvas.texts())
        self.assertEqual(canvas.count("image"), 0)

    def test_a_frame_without_an_alert_says_so(self) -> None:
        canvas = FakeCanvas()
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(OverlayState())
        overlay.draw_now()
        self.assertIn("no alerts", canvas.texts())

    def test_markers_off_the_small_window_are_skipped(self) -> None:
        canvas = FakeCanvas()
        state = OverlayState(
            players=((0.0, 0.0),), mobs=((10000.0, 10000.0),), resources=((0.5, 0.5),)
        )
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(state)
        overlay.draw_now()
        # The player marker is a circle (two ovals), the near resource a square
        # (one backdrop oval and one rectangle), and the far mob is skipped.
        self.assertEqual(canvas.count("oval"), 3)
        self.assertEqual(canvas.count("rectangle"), 1)

    def test_the_player_and_the_attack_ring_are_drawn(self) -> None:
        canvas = FakeCanvas()
        state = OverlayState(local_player=(0.0, 0.0), under_attack=True)
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(state)
        overlay.draw_now()
        self.assertGreaterEqual(canvas.count("oval"), 3)

    def test_a_route_draws_the_same_line_as_the_main_map(self) -> None:
        canvas = FakeCanvas()
        state = OverlayState(route=((0.0, 0.0), (1.0, 1.0), (2.0, 1.0)))
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(state)
        overlay.draw_now()
        self.assertEqual(canvas.count("line"), 2)
        shadow, core = canvas.lines()
        self.assertEqual(shadow["fill"], ROUTE_SHADOW)
        self.assertEqual(shadow["width"], ROUTE_WIDTH)
        self.assertEqual(core["fill"], ACCENT)
        self.assertEqual(core["width"], ROUTE_CORE_WIDTH)

    def test_an_empty_route_draws_no_line(self) -> None:
        canvas = FakeCanvas()
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(OverlayState())
        overlay.draw_now()
        self.assertEqual(canvas.count("line"), 0)

    def test_a_route_needs_two_points(self) -> None:
        canvas = FakeCanvas()
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(OverlayState(route=((0.0, 0.0),)))
        overlay.draw_now()
        self.assertEqual(canvas.count("line"), 0)

    def test_the_route_goes_under_the_markers(self) -> None:
        canvas = FakeCanvas()
        state = OverlayState(route=((0.0, 0.0), (1.0, 1.0)), players=((0.5, 0.5),))
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(state)
        overlay.draw_now()
        kinds = canvas.kinds()
        self.assertLess(kinds.index("line"), kinds.index("oval"))

    def test_the_route_helper_skips_a_short_route(self) -> None:
        canvas = FakeCanvas()
        transform = overlay_transform(OverlayState(), 300, 250)
        self.assertFalse(draw_route_line(canvas, transform, ()))
        self.assertFalse(draw_route_line(canvas, transform, ((0.0, 0.0),)))
        self.assertTrue(
            draw_route_line(canvas, transform, ((0.0, 0.0), (1.0, 0.0)))
        )
        self.assertEqual(canvas.count("line"), 2)

    def test_a_close_button_is_drawn(self) -> None:
        canvas = FakeCanvas()
        overlay = make_overlay(canvas=canvas)
        overlay.update_state(OverlayState())
        overlay.draw_now()
        self.assertIn("×", canvas.texts())
        x1, y1, x2, y2 = close_box(300)
        self.assertGreater(x1, 0)
        self.assertGreater(x2, x1)
        self.assertGreater(y2, y1)

    def test_the_map_picture_is_asked_for_only_when_it_changes(self) -> None:
        state = OverlayState(zone_id="zone-1", hx=1.0, hy=2.0, zoom=1.0)
        self.assertEqual(background_key(state, 300, 250), background_key(state, 300, 250))
        self.assertNotEqual(
            background_key(state, 300, 250), background_key(state, 320, 250)
        )
        other_view = OverlayState(zone_id="zone-1", hx=1.5, hy=2.0, zoom=1.0)
        self.assertNotEqual(
            background_key(state, 300, 250), background_key(other_view, 300, 250)
        )


class OverlayTickTests(unittest.TestCase):
    def test_one_tick_draws_the_new_state_and_waits_again(self) -> None:
        window = FakeWindow()
        overlay = make_overlay(window=window)
        overlay.update_state(OverlayState(alerts=(OverlayAlert("player", "T8 log", 1.0),)))
        overlay.tick()
        self.assertIn("PLAYER · T8 log", overlay._canvas.texts())
        self.assertEqual(window.after_calls[0][0], OVERLAY_TICK_MS)
        self.assertEqual(len(window.after_calls), 1)
        self.assertEqual(overlay._after_id, "job-1")

    def test_a_tick_without_a_new_state_does_not_draw(self) -> None:
        window = FakeWindow()
        overlay = make_overlay(window=window)
        overlay.update_state(OverlayState())
        overlay.tick()
        drawn = overlay._canvas.deleted
        overlay.tick()
        self.assertEqual(overlay._canvas.deleted, drawn)
        self.assertEqual(len(window.after_calls), 2)

    def test_a_closed_overlay_does_not_start_the_timer(self) -> None:
        window = FakeWindow()
        overlay = make_overlay(window=window)
        overlay.close()
        overlay.start()
        self.assertEqual(window.after_calls, [])

    def test_close_tells_the_caller_once(self) -> None:
        calls: list[int] = []
        window = FakeWindow()
        overlay = make_overlay(window=window, on_close=lambda: calls.append(1))
        overlay.close()
        overlay.close()
        self.assertTrue(window.destroyed)
        self.assertEqual(calls, [1])

    def test_a_new_size_sets_a_new_place(self) -> None:
        window = FakeWindow()
        overlay = make_overlay(window=window)
        overlay.apply_settings(OverlaySettings(size="large", opacity=50))
        self.assertEqual(overlay._settings.size, "large")
        self.assertEqual(overlay._settings.opacity, 50)
        self.assertAlmostEqual(window.attribute_values["-alpha"], 0.5)
        width, height = overlay_size_pixels("large")
        self.assertTrue(window.geometry_values[-1].startswith(f"{width}x{height}"))


class OverlayHelperTests(unittest.TestCase):
    def test_world_points_keeps_only_complete_positions(self) -> None:
        items = [
            {"x": 1.0, "y": 2.0},
            {"x": 3.0},
            {"x": "bad", "y": 2.0},
            {"x": float("nan"), "y": 2.0},
        ]
        self.assertEqual(world_points(items), ((1.0, 2.0),))
        self.assertEqual(world_points(None), ())


if __name__ == "__main__":
    unittest.main()

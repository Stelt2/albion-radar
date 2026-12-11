"""Tkinter radar viewer with ``DrawImageMap`` alignment and A* resource pathfinding."""

from __future__ import annotations

import math
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any, Callable

from PIL import ImageTk

from ass_radar.relay.gamepad import VirtualXboxGamepad
from ass_radar.relay.map_alignment import (
    BASE_SCALE_PER_ZOOM,
    MAP_BG_HEX,
    DrawImageMapTransform,
    MapAlignmentManager,
)
from ass_radar.relay.pathfinding import (
    Grid,
    GridPoint,
    astar_path,
    compute_movement_step,
    grid_to_world,
    load_walkable_grid,
    world_to_grid,
)

LERP_ALPHA = 0.28
LERP_EPSILON = 0.01
POLL_INTERVAL_MS = 33
GAMEPAD_SNAPSHOT_TIMEOUT_SECONDS = 1.0
GATHER_TIMEOUT_SECONDS = 30.0
GATHER_CLUSTER_RADIUS = 1.0
GATHER_CONFIRM_SECONDS = 2.0
GATHER_MAX_PRESSES = 3
GATHER_NUDGE_SECONDS = 0.25
POST_GATHER_DELAY_SECONDS = 2.0
GRID_MAX_SIZE = 200
FINAL_APPROACH_CELLS = 2.0
ARRIVAL_RADIUS_CELLS = 0.4
WAYPOINT_RADIUS_CELLS = 0.6
SLOW_RADIUS_CELLS = 1.5
MIN_APPROACH_SPEED = 0.3
APPROACH_STALL_SECONDS = 2.0
RESOURCE_FILTERS = ("all", "fiber", "hide", "log", "ore", "rock")


class RadarGui:
    """Thread-safe Tkinter radar canvas with map rendering and A* resource navigation."""

    def __init__(
        self,
        *,
        title: str = "ass_radar",
        initial_zoom: float = 1.0,
        show_map_background: bool = True,
        show_height_mask: bool = True,
        root_dir: Path | None = None,
        mask_path: Path | None = None,
        mask_padding: int = 1,
        on_movement_step: Callable[[list[str], dict[str, Any] | None, bool], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._latest_snapshot: dict[str, Any] | None = None
        self._status_override: str | None = None
        self._dirty = True

        self._map_alignment = MapAlignmentManager(root_dir=root_dir)
        self._mask_override = mask_path
        self._mask_padding = max(0, int(mask_padding))
        self._on_movement_step = on_movement_step

        self._target_hx = 0.0
        self._target_hy = 0.0
        self._hx = 0.0
        self._hy = 0.0
        self._has_local_position = False
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._drag_last_screen: tuple[int, int] | None = None
        self._cursor_screen: tuple[int, int] | None = None

        self._bg_cache_key: tuple[Any, ...] | None = None
        self._bg_photo: ImageTk.PhotoImage | None = None

        self._walkable_grid: Grid | None = None
        self._grid_width = 0
        self._grid_height = 0
        self._grid_zone_key: tuple[Any, ...] | None = None
        self._selected_resource_id: Any = None
        self._target_resource: dict[str, Any] | None = None
        self._path_goal_grid: GridPoint | None = None
        self._waypoints: list[GridPoint] = []
        self._active_dirs: list[str] = []
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at: float | None = None
        self._active_speed = 1.0
        self._auto_move_enabled = False
        self._auto_move_phase = "travel"
        self._virtual_gamepad: VirtualXboxGamepad | None = None
        self._last_snapshot_received_at: float | None = None
        self._gather_target: dict[str, Any] | None = None
        self._gather_deadline: float | None = None
        self._gather_cluster_ids: set[Any] = set()
        self._gather_presses = 0
        self._gather_next_press_at: float | None = None
        self._remount_deadline: float | None = None
        self._under_attack_alert_active = False

        self._root = tk.Tk()
        self._root.title(title)
        self._root.geometry("940x940")
        self._root.minsize(600, 580)
        self._root.configure(bg=MAP_BG_HEX)

        self._show_map_background = tk.BooleanVar(value=bool(show_map_background))
        self._show_height_mask = tk.BooleanVar(value=bool(show_height_mask))
        self._show_players = tk.BooleanVar(value=True)
        self._show_mobs = tk.BooleanVar(value=True)
        self._show_resources = tk.BooleanVar(value=True)
        self._show_chests = tk.BooleanVar(value=True)
        self._show_objects = tk.BooleanVar(value=True)
        self._show_labels = tk.BooleanVar(value=True)
        self._path_to_resource = tk.BooleanVar(value=True)
        self._resource_filter = tk.StringVar(value="all")
        self._zoom_var = tk.DoubleVar(value=max(0.1, min(6.0, float(initial_zoom))))
        self._status_var = tk.StringVar(value="Waiting for radar packets...")

        self._build_ui()

    def _build_ui(self) -> None:
        controls = ttk.Frame(self._root, padding=(8, 6))
        controls.pack(side=tk.TOP, fill=tk.X)

        row1 = ttk.Frame(controls)
        row1.pack(side=tk.TOP, fill=tk.X)
        ttk.Checkbutton(
            row1, text="Map background", variable=self._show_map_background, command=self._mark_dirty
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            row1, text="Height mask", variable=self._show_height_mask, command=self._mark_dirty
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            row1, text="Labels", variable=self._show_labels, command=self._mark_dirty
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Label(row1, text="Zoom:").pack(side=tk.LEFT, padx=(6, 4))
        ttk.Scale(
            row1,
            from_=0.1,
            to=6.0,
            orient=tk.HORIZONTAL,
            variable=self._zoom_var,
            command=lambda _value: self._mark_dirty(),
            length=130,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(row1, text="Fit to screen", command=self.fit_to_screen).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(row1, text="Reset / Center", command=self.reset_view).pack(side=tk.LEFT)

        row2 = ttk.Frame(controls)
        row2.pack(side=tk.TOP, fill=tk.X, pady=(4, 0))
        for text, var in (
            ("Players", self._show_players),
            ("Mobs", self._show_mobs),
            ("Resources", self._show_resources),
            ("Chests", self._show_chests),
            ("Objects", self._show_objects),
        ):
            ttk.Checkbutton(row2, text=text, variable=var, command=self._mark_dirty).pack(
                side=tk.LEFT, padx=(0, 8)
            )
        ttk.Checkbutton(
            row2,
            text="Path to resource",
            variable=self._path_to_resource,
            command=self._on_path_option_changed,
        ).pack(side=tk.LEFT, padx=(8, 4))
        combo = ttk.Combobox(
            row2,
            textvariable=self._resource_filter,
            values=RESOURCE_FILTERS,
            state="readonly",
            width=8,
        )
        combo.pack(side=tk.LEFT, padx=(0, 6))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._on_path_option_changed())
        ttk.Button(row2, text="Repath", command=self.recompute_path).pack(side=tk.LEFT)
        self._auto_move_button = ttk.Button(
            row2, text="Start auto move", command=self.toggle_auto_move
        )
        self._auto_move_button.pack(side=tk.LEFT, padx=(6, 0))

        self._canvas = tk.Canvas(
            self._root,
            bg=MAP_BG_HEX,
            highlightthickness=0,
        )
        self._canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._canvas.bind("<Configure>", lambda _event: self._mark_dirty())
        self._canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self._canvas.bind("<ButtonPress-1>", self._on_drag_start)
        self._canvas.bind("<B1-Motion>", self._on_drag_move)
        self._canvas.bind("<ButtonRelease-1>", self._on_drag_end)
        self._canvas.bind("<Button-3>", self._on_right_click)
        self._canvas.bind("<Motion>", self._on_mouse_move)
        self._canvas.bind("<Double-Button-1>", lambda _event: self.reset_view())

        status_bar = ttk.Label(
            self._root,
            textvariable=self._status_var,
            anchor=tk.W,
            padding=(8, 4),
        )
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    def current_movement_state(self) -> tuple[list[str], dict[str, Any] | None, bool, list[GridPoint]]:
        """Return ``(active_directions, target_resource, arrived, remaining_waypoints)``."""
        return (
            list(self._active_dirs),
            dict(self._target_resource) if self._target_resource is not None else None,
            self._path_arrived,
            list(self._waypoints),
        )

    def _on_path_option_changed(self) -> None:
        self._selected_resource_id = None
        self._waypoints = []
        self._path_goal_grid = None
        self._active_dirs = []
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._active_speed = 1.0
        if not self._path_to_resource.get() and self._auto_move_enabled:
            self._auto_move_enabled = False
            self._auto_move_phase = "travel"
            self._gather_target = None
            self._auto_move_button.configure(text="Start auto move")
            self.set_status("Auto movement stopped: pathfinding disabled")
        self._update_virtual_gamepad()
        self._mark_dirty()

    def toggle_auto_move(self) -> None:
        if self._auto_move_enabled:
            self._auto_move_enabled = False
            self._auto_move_phase = "travel"
            self._gather_target = None
            self._gather_deadline = None
            self._remount_deadline = None
            self._auto_move_button.configure(text="Start auto move")
            self.set_status("Auto movement stopped")
            self._update_virtual_gamepad()
            return

        try:
            if self._virtual_gamepad is None:
                self._virtual_gamepad = VirtualXboxGamepad()
        except (OSError, RuntimeError) as exc:
            self.set_status(f"Auto movement unavailable: {exc}")
            return

        self._auto_move_enabled = True
        self._auto_move_phase = "travel"
        self._gather_target = None
        self._gather_deadline = None
        self._remount_deadline = None
        self._under_attack_alert_active = False
        self._auto_move_button.configure(text="Stop auto move")
        self.set_status("Auto movement active")
        self._update_virtual_gamepad()

    def _update_virtual_gamepad(self) -> None:
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return
        if (
            not self._auto_move_enabled
            or not self._path_to_resource.get()
            or self._path_arrived
            or self._path_unreachable
            or not self._active_dirs
            or self._snapshot_is_stale()
        ):
            try:
                gamepad.release()
            except (OSError, RuntimeError) as exc:
                self._stop_auto_move(f"Auto movement stopped: {exc}")
            return
        try:
            gamepad.set_directions(self._active_dirs, speed=self._active_speed)
        except (OSError, RuntimeError) as exc:
            self._stop_auto_move(f"Auto movement stopped: {exc}")

    def _snapshot_is_stale(self) -> bool:
        with self._lock:
            received_at = self._last_snapshot_received_at
        return (
            received_at is None
            or time.monotonic() - received_at > GAMEPAD_SNAPSHOT_TIMEOUT_SECONDS
        )

    def _stop_auto_move(self, status: str) -> None:
        self._auto_move_enabled = False
        self._auto_move_phase = "travel"
        self._gather_target = None
        self._gather_deadline = None
        self._gather_cluster_ids = set()
        self._gather_presses = 0
        self._gather_next_press_at = None
        self._auto_move_button.configure(text="Start auto move")
        self.set_status(status)

    def _check_under_attack_after_arrival(self, snapshot: dict[str, Any]) -> None:
        local_player = snapshot.get("localPlayer") or {}
        under_attack = bool(local_player.get("underAttack"))
        if under_attack and not self._under_attack_alert_active:
            self._root.bell()
        self._under_attack_alert_active = under_attack

    def _begin_gathering(self, snapshot: dict[str, Any], target: dict[str, Any]) -> None:
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return
        try:
            gamepad.release()
            self._check_under_attack_after_arrival(snapshot)
            gamepad.press_right_bumper()
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto gathering stopped: {exc}")
            return
        self._gather_target = dict(target)
        self._gather_deadline = time.monotonic() + GATHER_TIMEOUT_SECONDS
        self._gather_cluster_ids = self._gather_cluster_ids_for(snapshot, target)
        self._gather_presses = 1
        self._gather_next_press_at = time.monotonic() + GATHER_CONFIRM_SECONDS
        self._auto_move_phase = "gathering"
        self.set_status(f"Gathering {_resource_label(target)}")

    def _gather_cluster(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Return every resource that sits on the same spot as ``target``."""
        resources = snapshot.get("resources") or []
        target_x = float(target.get("x", 0.0))
        target_y = float(target.get("y", 0.0))
        return [
            resource
            for resource in resources
            if math.hypot(
                float(resource.get("x", 0.0)) - target_x,
                float(resource.get("y", 0.0)) - target_y,
            )
            <= GATHER_CLUSTER_RADIUS
        ]

    def _gather_cluster_ids_for(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> set[Any]:
        return {
            resource.get("id")
            for resource in self._gather_cluster(snapshot, target)
            if resource.get("id") is not None
        }

    def _cell_size(self) -> float:
        bounds = self._map_alignment.active_bounds
        return max(float(bounds.extent) / max(float(self._grid_width), 1.0), 1e-6)

    def _press_gather_with_nudge(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> bool:
        """Step a little toward the target and press the gather button again."""
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return False
        local_player = snapshot.get("localPlayer") or {}
        dx = float(target.get("x", 0.0)) - float(local_player.get("x", 0.0))
        dy = float(target.get("y", 0.0)) - float(local_player.get("y", 0.0))
        dirs: list[str] = []
        if abs(dx) > 0.05:
            dirs.append("right" if dx > 0.0 else "left")
        if abs(dy) > 0.05:
            dirs.append("down" if dy > 0.0 else "up")
        try:
            if dirs:
                gamepad.set_directions(dirs, speed=0.5)
                time.sleep(GATHER_NUDGE_SECONDS)
            gamepad.release()
            self._check_under_attack_after_arrival(snapshot)
            gamepad.press_right_bumper()
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto gathering stopped: {exc}")
            return False
        return True

    def _start_post_gather(self) -> None:
        gamepad = self._virtual_gamepad
        if gamepad is not None:
            try:
                gamepad.release()
                gamepad.tap_left_thumb()
            except (OSError, RuntimeError) as exc:
                self._stop_auto_move(f"Post-gather action failed: {exc}")
                return
        self._auto_move_phase = "post_gather"
        self._gather_cluster_ids = set()
        self._gather_presses = 0
        self._gather_next_press_at = None
        self._remount_deadline = time.monotonic() + POST_GATHER_DELAY_SECONDS
        self.set_status("Resource depleted; preparing next target")

    def _update_gathering(self, snapshot: dict[str, Any]) -> None:
        if self._auto_move_phase == "post_gather":
            if self._remount_deadline is not None and time.monotonic() >= self._remount_deadline:
                self._auto_move_phase = "travel"
                self._gather_target = None
                self._gather_deadline = None
                self._remount_deadline = None
                self._selected_resource_id = None
                self._path_goal_grid = None
                self._waypoints = []
                self._path_arrived = False
                self._path_unreachable = False
                self._final_approach_active = False
                self._approach_started_at = None
                self._active_speed = 1.0
            return

        self._check_under_attack_after_arrival(snapshot)
        target = self._gather_target
        if target is None:
            return

        # Several resources can sit on one spot and the game may grab a
        # neighbour. Treat the whole cluster as the target, so any node that
        # disappears counts as a successful gather.
        cluster = self._gather_cluster(snapshot, target)
        current_ids = {
            resource.get("id") for resource in cluster if resource.get("id") is not None
        }
        if self._gather_cluster_ids:
            gathered = bool(self._gather_cluster_ids - current_ids)
        else:
            gathered = not cluster
        if gathered:
            self._start_post_gather()
            return

        # Only press again when the character is not in reach, so a long
        # harvest in progress is never restarted.
        local_player = snapshot.get("localPlayer") or {}
        target_distance = math.hypot(
            float(target.get("x", 0.0)) - float(local_player.get("x", 0.0)),
            float(target.get("y", 0.0)) - float(local_player.get("y", 0.0)),
        )
        in_reach = target_distance <= 2.0 * ARRIVAL_RADIUS_CELLS * self._cell_size()

        now = time.monotonic()
        press_due = self._gather_next_press_at is not None and now >= self._gather_next_press_at
        if press_due and not in_reach and self._gather_presses < GATHER_MAX_PRESSES:
            self._gather_presses += 1
            self._gather_next_press_at = now + GATHER_CONFIRM_SECONDS
            if not self._press_gather_with_nudge(snapshot, target):
                return
            self.set_status(
                f"Gathering {_resource_label(target)} "
                f"(press {self._gather_presses}/{GATHER_MAX_PRESSES})"
            )
            return

        if press_due and not in_reach and self._gather_presses >= GATHER_MAX_PRESSES:
            self._stop_auto_move(
                f"Auto movement stopped: could not reach {_resource_label(target)}"
            )
            return

        timed_out = self._gather_deadline is not None and now >= self._gather_deadline
        if timed_out:
            self._start_post_gather()

    def recompute_path(self) -> None:
        """Force A* path recalculation on the next UI tick."""
        self._waypoints = []
        self._path_goal_grid = None
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._mark_dirty()

    def fit_to_screen(self) -> None:
        """Fit the 45°-rotated active zone map into the current canvas viewport."""
        vw = max(self._canvas.winfo_width(), 100)
        vh = max(self._canvas.winfo_height(), 100)
        bounds = self._map_alignment.active_bounds
        rotated_span = bounds.extent * math.sqrt(2.0)
        fit_zoom = min(vw, vh) / max(BASE_SCALE_PER_ZOOM * rotated_span, 1e-6)
        self._zoom_var.set(max(0.1, min(6.0, fit_zoom)))
        self._pan_x = bounds.center_x - self._hx
        self._pan_y = -bounds.center_y - self._hy
        self._mark_dirty()

    def reset_view(self) -> None:
        """Reset zoom to 1.0 and snap view center back onto the interpolated local player."""
        self._zoom_var.set(1.0)
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._hx = self._target_hx
        self._hy = self._target_hy
        self._mark_dirty()

    def _current_transform(self, width: int | None = None, height: int | None = None) -> DrawImageMapTransform:
        vw = width if width is not None else max(self._canvas.winfo_width(), 100)
        vh = height if height is not None else max(self._canvas.winfo_height(), 100)
        return DrawImageMapTransform(
            bounds=self._map_alignment.active_bounds,
            viewport_width=vw,
            viewport_height=vh,
            zoom=float(self._zoom_var.get()),
            hx=self._hx + self._pan_x,
            hy=self._hy + self._pan_y,
        )

    def world_to_screen(self, wx: float, wy: float) -> tuple[float, float]:
        """Convert world coordinates to canvas pixel coordinates."""
        return self._current_transform().world_to_screen(wx, wy)

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """Convert canvas pixel coordinates back to world coordinates."""
        return self._current_transform().screen_to_world(sx, sy)

    def _mark_dirty(self) -> None:
        with self._lock:
            self._dirty = True

    def _on_drag_start(self, event: tk.Event[Any]) -> None:
        self._drag_last_screen = (int(event.x), int(event.y))

    def _on_drag_move(self, event: tk.Event[Any]) -> None:
        if self._drag_last_screen is None:
            self._drag_last_screen = (int(event.x), int(event.y))
            return
        transform = self._current_transform()
        prev_wx, prev_wy = transform.screen_to_world(*self._drag_last_screen)
        cur_wx, cur_wy = transform.screen_to_world(event.x, event.y)
        self._pan_x += prev_wx - cur_wx
        self._pan_y += -(prev_wy - cur_wy)
        self._drag_last_screen = (int(event.x), int(event.y))
        self._mark_dirty()

    def _on_drag_end(self, _event: tk.Event[Any]) -> None:
        self._drag_last_screen = None

    def _on_right_click(self, event: tk.Event[Any]) -> None:
        """Right-click near a resource to lock A* onto it, or empty space for auto-nearest."""
        with self._lock:
            snapshot = self._latest_snapshot
        if snapshot is None:
            return
        transform = self._current_transform()
        best_id = None
        best_dist = 24.0
        for item in snapshot.get("resources") or []:
            sx, sy = transform.world_to_screen(float(item.get("x", 0.0)), float(item.get("y", 0.0)))
            dist = math.hypot(sx - event.x, sy - event.y)
            if dist <= best_dist:
                best_dist = dist
                best_id = item.get("id")
        self._selected_resource_id = best_id
        self.recompute_path()

    def _on_mouse_move(self, event: tk.Event[Any]) -> None:
        self._cursor_screen = (int(event.x), int(event.y))
        self._mark_dirty()

    def _on_mouse_wheel(self, event: tk.Event[Any]) -> None:
        current_zoom = float(self._zoom_var.get())
        factor = 1.12 if event.delta > 0 else (1.0 / 1.12)
        self._zoom_var.set(max(0.1, min(6.0, current_zoom * factor)))
        self._mark_dirty()

    def update_snapshot(self, snapshot: dict[str, Any]) -> None:
        """Store a new snapshot from any thread for the next UI tick."""
        with self._lock:
            self._latest_snapshot = snapshot
            self._last_snapshot_received_at = time.monotonic()
            self._dirty = True

    def set_status(self, message: str) -> None:
        """Set a status message from any thread."""
        with self._lock:
            self._status_override = message
            self._dirty = True

    def close(self) -> None:
        """Request window closure from any thread."""
        try:
            self._root.after(0, self._close_window)
        except tk.TclError:
            pass

    def _close_window(self) -> None:
        if self._virtual_gamepad is not None:
            self._virtual_gamepad.close()
            self._virtual_gamepad = None
        self._auto_move_enabled = False
        self._root.destroy()

    def run(self, *, on_close: Any = None) -> None:
        """Start the Tkinter mainloop on the calling (main) thread."""

        def handle_close() -> None:
            self._close_gamepad()
            if on_close is not None:
                on_close()
            self._root.destroy()

        self._root.protocol("WM_DELETE_WINDOW", handle_close)
        self._poll()
        self._root.mainloop()

    def _close_gamepad(self) -> None:
        if self._virtual_gamepad is not None:
            self._virtual_gamepad.close()
            self._virtual_gamepad = None
        self._auto_move_enabled = False
        self._auto_move_phase = "travel"
        self._gather_target = None

    def _poll(self) -> None:
        with self._lock:
            snapshot = self._latest_snapshot
            status_override = self._status_override
            should_draw = self._dirty
            self._dirty = False

        if snapshot is not None:
            zone_changed = self._sync_zone_and_target(snapshot)
            lerping = self._step_lerp(snap=zone_changed)
            if should_draw or zone_changed or lerping:
                self._update_resource_path(snapshot)
                should_draw = True

        self._update_virtual_gamepad()
        if should_draw:
            if snapshot is not None:
                self._draw_snapshot(snapshot, status_override=status_override)
            else:
                self._draw_empty(status_override=status_override)
        self._root.after(POLL_INTERVAL_MS, self._poll)

    def _sync_zone_and_target(self, snapshot: dict[str, Any]) -> bool:
        zone = snapshot.get("zone") or {}
        map_id = zone.get("mapId")
        session_id = zone.get("sessionId")
        zone_changed = self._map_alignment.on_zone_change(
            map_id, session_id, mask_override=self._mask_override
        )
        if zone_changed:
            self._bg_cache_key = None
            self._bg_photo = None
            self._pan_x = 0.0
            self._pan_y = 0.0
            self._has_local_position = False
            self._selected_resource_id = None
            self._target_resource = None
            self._waypoints = []
            self._path_goal_grid = None
            self._active_dirs = []
            self._path_arrived = False
            self._path_unreachable = False
            self._final_approach_active = False
            self._approach_started_at = None
            self._active_speed = 1.0
            self._auto_move_phase = "travel"
            self._gather_target = None
            self._gather_deadline = None
            self._remount_deadline = None
            self._under_attack_alert_active = False
            self._ensure_walkable_grid()

        local_player = snapshot.get("localPlayer") or {}
        lpx = float(local_player.get("x", 0.0))
        lpy = float(local_player.get("y", 0.0))
        self._target_hx = lpx
        self._target_hy = -lpy
        return zone_changed

    def _ensure_walkable_grid(self) -> None:
        zone_key = (
            self._map_alignment.active_zone_id,
            self._map_alignment.active_session_id,
            self._map_alignment.active_mask_is_explicit,
        )
        if self._grid_zone_key == zone_key and self._walkable_grid is not None:
            return
        self._grid_zone_key = zone_key
        mask_img = self._map_alignment.active_mask_image
        if mask_img is None:
            self._grid_width = GRID_MAX_SIZE
            self._grid_height = GRID_MAX_SIZE
            self._walkable_grid = [[True] * GRID_MAX_SIZE for _ in range(GRID_MAX_SIZE)]
            return
        threshold = 128 if self._map_alignment.active_mask_is_explicit else 52
        grid = load_walkable_grid(
            image=mask_img,
            padding=self._mask_padding,
            threshold=threshold,
            max_size=GRID_MAX_SIZE,
        )
        self._grid_height = len(grid)
        self._grid_width = len(grid[0]) if self._grid_height else 0
        self._walkable_grid = grid

    def _select_target_resource(self, snapshot: dict[str, Any], lpx: float, lpy: float) -> dict[str, Any] | None:
        resources = snapshot.get("resources") or []
        if not resources:
            self._selected_resource_id = None
            return None
        if self._selected_resource_id is not None:
            for item in resources:
                if item.get("id") == self._selected_resource_id:
                    return item
            self._selected_resource_id = None

        family_filter = self._resource_filter.get()
        candidates = [
            item
            for item in resources
            if family_filter == "all" or item.get("type") == family_filter
        ]
        if not candidates:
            return None
        return min(
            candidates,
            key=lambda item: math.hypot(float(item.get("x", 0.0)) - lpx, float(item.get("y", 0.0)) - lpy),
        )

    def _update_resource_path(self, snapshot: dict[str, Any]) -> None:
        if self._auto_move_enabled and self._auto_move_phase != "travel":
            self._update_gathering(snapshot)
            return

        if not self._path_to_resource.get():
            self._target_resource = None
            self._waypoints = []
            self._active_dirs = []
            self._path_arrived = False
            self._path_unreachable = False
            self._final_approach_active = False
            self._approach_started_at = None
            self._active_speed = 1.0
            return

        self._ensure_walkable_grid()
        if self._walkable_grid is None or self._grid_width <= 0 or self._grid_height <= 0:
            self._active_dirs = []
            return

        local_player = snapshot.get("localPlayer")
        if not isinstance(local_player, dict) or "x" not in local_player or "y" not in local_player:
            self._target_resource = None
            self._waypoints = []
            self._active_dirs = []
            self._path_arrived = False
            self._path_unreachable = False
            self._final_approach_active = False
            self._approach_started_at = None
            self._active_speed = 1.0
            return
        lpx = float(local_player.get("x", 0.0))
        lpy = float(local_player.get("y", 0.0))
        target = self._select_target_resource(snapshot, lpx, lpy)
        self._target_resource = target
        if target is None:
            self._waypoints = []
            self._path_goal_grid = None
            self._active_dirs = []
            self._path_arrived = False
            self._path_unreachable = False
            self._final_approach_active = False
            self._approach_started_at = None
            self._active_speed = 1.0
            if self._on_movement_step is not None:
                self._on_movement_step([], None, False)
            return

        bounds = self._map_alignment.active_bounds
        start_grid = world_to_grid(
            lpx,
            lpy,
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=self._grid_width,
            grid_height=self._grid_height,
        )
        goal_grid_float = world_to_grid(
            float(target.get("x", 0.0)),
            float(target.get("y", 0.0)),
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=self._grid_width,
            grid_height=self._grid_height,
        )
        goal_cell = (round(goal_grid_float[0]), round(goal_grid_float[1]))

        cell_size = max(float(bounds.extent) / max(float(self._grid_width), 1.0), 1e-6)
        target_x = float(target.get("x", 0.0))
        target_y = float(target.get("y", 0.0))
        target_distance = math.hypot(target_x - lpx, target_y - lpy)
        close_distance = FINAL_APPROACH_CELLS * cell_size

        if self._final_approach_active and target_distance > 2.0 * close_distance:
            self._final_approach_active = False
            self._approach_started_at = None
            self._waypoints = []
            self._path_goal_grid = None

        need_repath = (
            self._path_goal_grid != goal_cell
            or (
                not self._waypoints
                and not self._path_arrived
                and not self._path_unreachable
                and not self._final_approach_active
            )
            or (
                bool(self._waypoints)
                and math.hypot(self._waypoints[0][0] - start_grid[0], self._waypoints[0][1] - start_grid[1]) > 8.0
            )
        )
        if need_repath:
            self._path_goal_grid = goal_cell
            self._waypoints = astar_path(self._walkable_grid, start=start_grid, goal=goal_grid_float)
            self._path_unreachable = len(self._waypoints) == 0
            self._final_approach_active = False
            self._approach_started_at = None

        if not self._waypoints and not self._final_approach_active:
            self._active_dirs = []
            self._active_speed = 1.0
            self._path_arrived = False
        else:
            world_waypoints: list[tuple[float, float]] = [
                grid_to_world(
                    gx,
                    gy,
                    center_x=bounds.center_x,
                    center_y=bounds.center_y,
                    extent=bounds.extent,
                    grid_width=self._grid_width,
                    grid_height=self._grid_height,
                )
                for gx, gy in self._waypoints
            ]
            if self._final_approach_active:
                world_waypoints.append((target_x, target_y))
            elif (
                world_waypoints
                and target_distance <= close_distance
                and math.hypot(world_waypoints[-1][0] - target_x, world_waypoints[-1][1] - target_y)
                <= close_distance
            ):
                # The path ends on a grid cell; steer the last leg to the real target.
                world_waypoints.append((target_x, target_y))
                self._final_approach_active = True

            dirs, remaining, arrived, speed = compute_movement_step(
                (lpx, lpy),
                world_waypoints,
                waypoint_radius=WAYPOINT_RADIUS_CELLS * cell_size,
                final_radius=ARRIVAL_RADIUS_CELLS * cell_size,
                final_slow_radius=SLOW_RADIUS_CELLS * cell_size,
                min_speed=MIN_APPROACH_SPEED,
            )
            consumed = len(world_waypoints) - len(remaining)
            if consumed < len(self._waypoints):
                self._waypoints = self._waypoints[consumed:]
            else:
                self._waypoints = []

            if not arrived and target_distance <= close_distance:
                now = time.monotonic()
                if self._approach_started_at is None:
                    self._approach_started_at = now
                elif now - self._approach_started_at >= APPROACH_STALL_SECONDS:
                    # Blocked by an obstacle: gather from here instead of pressing on.
                    arrived = True
                    dirs = []
                    self._waypoints = []
            else:
                self._approach_started_at = None

            self._active_dirs = dirs
            self._active_speed = 0.0 if arrived else speed
            self._path_arrived = arrived

        if self._on_movement_step is not None:
            self._on_movement_step(list(self._active_dirs), dict(target), self._path_arrived)
        if self._auto_move_enabled and self._path_arrived and target is not None:
            self._begin_gathering(snapshot, target)

    def _step_lerp(self, *, snap: bool = False) -> bool:
        if snap or not self._has_local_position:
            self._hx = self._target_hx
            self._hy = self._target_hy
            self._has_local_position = True
            return True
        dx = self._target_hx - self._hx
        dy = self._target_hy - self._hy
        if abs(dx) <= LERP_EPSILON and abs(dy) <= LERP_EPSILON:
            if dx != 0.0 or dy != 0.0:
                self._hx = self._target_hx
                self._hy = self._target_hy
                return True
            return False
        self._hx += dx * LERP_ALPHA
        self._hy += dy * LERP_ALPHA
        return True

    def _draw_empty(self, *, status_override: str | None = None) -> None:
        width = max(self._canvas.winfo_width(), 100)
        height = max(self._canvas.winfo_height(), 100)
        transform = self._current_transform(width, height)
        self._canvas.delete("all")
        self._canvas.configure(bg=MAP_BG_HEX)
        self._draw_map_background(transform)
        self._draw_grid(transform)
        cx, cy = transform.radar_center
        self._canvas.create_oval(cx - 5, cy - 5, cx + 5, cy + 5, fill="#22d3ee", outline="")
        if status_override:
            self._status_var.set(status_override)

    def _draw_map_background(self, transform: DrawImageMapTransform) -> None:
        show_map = self._show_map_background.get()
        show_mask = self._show_height_mask.get()
        image = self._map_alignment.active_image if show_map else None
        overlay = (
            self._map_alignment.active_mask_overlay
            if show_mask and self._map_alignment.active_mask_is_explicit
            else None
        )
        if image is None and overlay is None:
            return
        zone_key = self._map_alignment.active_zone_id or ""
        cache_key = (
            zone_key,
            image is not None,
            overlay is not None,
            round(transform.hx, 3),
            round(transform.hy, 3),
            round(transform.zoom, 4),
            transform.viewport_width,
            transform.viewport_height,
        )
        if self._bg_cache_key != cache_key or self._bg_photo is None:
            rendered = transform.render_map_with_overlay(
                image,
                overlay,
                show_map=show_map,
                show_overlay=show_mask,
            )
            if rendered is None:
                return
            self._bg_photo = ImageTk.PhotoImage(rendered)
            self._bg_cache_key = cache_key
        self._canvas.create_image(0, 0, image=self._bg_photo, anchor=tk.NW)

    def _draw_grid(self, transform: DrawImageMapTransform) -> None:
        bounds = transform.bounds
        corners = [
            transform.world_to_screen(bounds.min_x, bounds.min_y),
            transform.world_to_screen(bounds.max_x, bounds.min_y),
            transform.world_to_screen(bounds.max_x, bounds.max_y),
            transform.world_to_screen(bounds.min_x, bounds.max_y),
        ]
        flat = [coord for pt in corners for coord in pt]
        self._canvas.create_polygon(*flat, fill="", outline="#334155")
        cx, cy = transform.radar_center
        self._canvas.create_line(cx - 12, cy, cx + 12, cy, fill="#334155")
        self._canvas.create_line(cx, cy - 12, cx, cy + 12, fill="#334155")

    def _draw_resource_path(self, transform: DrawImageMapTransform, lpx: float, lpy: float) -> None:
        if not self._path_to_resource.get():
            return
        target = self._target_resource
        if target is not None:
            tx, ty = transform.world_to_screen(float(target.get("x", 0.0)), float(target.get("y", 0.0)))
            self._canvas.create_oval(tx - 9, ty - 9, tx + 9, ty + 9, outline="#22c55e", width=2)

        if self._waypoints and self._grid_width > 0 and self._grid_height > 0:
            bounds = transform.bounds
            points: list[float] = list(transform.world_to_screen(lpx, lpy))
            for gx, gy in self._waypoints:
                wx, wy = grid_to_world(
                    gx,
                    gy,
                    center_x=bounds.center_x,
                    center_y=bounds.center_y,
                    extent=bounds.extent,
                    grid_width=self._grid_width,
                    grid_height=self._grid_height,
                )
                sx, sy = transform.world_to_screen(wx, wy)
                points.extend((sx, sy))
            if len(points) >= 4:
                self._canvas.create_line(*points, fill="#38bdf8", width=2, dash=(6, 3))

        if target is None:
            hud_text = "Path: waiting for resource"
        elif self._path_arrived:
            hud_text = f"Path -> {_resource_label(target)}: ARRIVED"
        elif self._path_unreachable:
            hud_text = f"Path -> {_resource_label(target)}: NO PATH"
        else:
            move_str = "+".join(self._active_dirs) if self._active_dirs else "hold"
            hud_text = f"Path -> {_resource_label(target)} | Move: {move_str} ({len(self._waypoints)} wp)"
        self._canvas.create_text(
            10,
            10,
            text=hud_text,
            fill="#38bdf8",
            anchor=tk.NW,
            font=("Consolas", 10, "bold"),
        )

    def _draw_snapshot(self, snapshot: dict[str, Any], *, status_override: str | None = None) -> None:
        width = max(self._canvas.winfo_width(), 100)
        height = max(self._canvas.winfo_height(), 100)
        transform = self._current_transform(width, height)

        self._canvas.delete("all")
        self._canvas.configure(bg=MAP_BG_HEX)
        self._draw_map_background(transform)
        self._draw_grid(transform)

        local_player = snapshot.get("localPlayer") or {}
        lx = float(local_player.get("x", 0.0))
        ly = float(local_player.get("y", 0.0))
        self._draw_resource_path(transform, lx, ly)

        show_labels = self._show_labels.get()
        buckets = (
            (self._show_objects.get(), snapshot.get("objects") or [], "#60a5fa", "triangle", _object_label),
            (self._show_chests.get(), snapshot.get("chests") or [], "#c084fc", "diamond", _chest_label),
            (self._show_resources.get(), snapshot.get("resources") or [], "#4ade80", "square", _resource_label),
            (self._show_mobs.get(), snapshot.get("mobs") or [], "#fbbf24", "circle", _mob_label),
            (self._show_players.get(), snapshot.get("players") or [], "#f87171", "circle", _player_label),
        )
        for enabled, items, color, shape, label_fn in buckets:
            if not enabled:
                continue
            for item in items:
                sx, sy = transform.world_to_screen(float(item.get("x", 0.0)), float(item.get("y", 0.0)))
                if not (-40 <= sx <= width + 40 and -40 <= sy <= height + 40):
                    continue
                self._draw_marker(sx, sy, color=color, shape=shape)
                if show_labels:
                    text = label_fn(item)
                    if text:
                        self._canvas.create_text(
                            sx + 7,
                            sy - 7,
                            text=text,
                            fill=color,
                            anchor=tk.SW,
                            font=("Consolas", 9),
                        )

        lsx, lsy = transform.world_to_screen(lx, ly)
        under_attack = bool(local_player.get("underAttack"))
        if under_attack:
            self._canvas.create_oval(lsx - 11, lsy - 11, lsx + 11, lsy + 11, outline="#ef4444", width=2.5)
            self._canvas.create_text(
                width - 12,
                10,
                text="UNDER ATTACK",
                fill="#ef4444",
                anchor=tk.NE,
                font=("Consolas", 11, "bold"),
            )
        self._canvas.create_oval(lsx - 5, lsy - 5, lsx + 5, lsy + 5, fill="#22d3ee", outline="#ecfeff", width=1.5)

        zone = snapshot.get("zone") or {}
        meta = self._map_alignment.active_metadata
        zone_name = meta.name if meta is not None else (zone.get("name") or zone.get("mapId") or "unknown")
        tier_suffix = f" T{meta.tier}" if meta is not None and meta.tier is not None else ""
        pvp_suffix = f" ({meta.pvp_type})" if meta is not None and meta.pvp_type else ""
        hp = local_player.get("health")
        max_hp = local_player.get("maxHealth")
        hp_suffix = ""
        if hp is not None:
            hp_suffix = f" | HP: {hp:.0f}/{max_hp:.0f}" if max_hp is not None else f" | HP: {hp:.0f}"
        attack_suffix = " [UNDER ATTACK]" if under_attack else ""
        counts = (
            f"P:{len(snapshot.get('players') or [])} "
            f"M:{len(snapshot.get('mobs') or [])} "
            f"R:{len(snapshot.get('resources') or [])} "
            f"C:{len(snapshot.get('chests') or [])} "
            f"O:{len(snapshot.get('objects') or [])}"
        )
        cursor_suffix = ""
        if self._cursor_screen is not None:
            cwx, cwy = transform.screen_to_world(*self._cursor_screen)
            cursor_suffix = f" | Cursor: ({cwx:.1f}, {cwy:.1f})"
        status = (
            f"Zone: {zone_name}{tier_suffix}{pvp_suffix} | You: ({lx:.1f}, {ly:.1f}){hp_suffix}{attack_suffix} | "
            f"{counts} | Zoom: {transform.zoom:.2f}x | Rev: {snapshot.get('revision', 0)}{cursor_suffix}"
        )
        if status_override:
            status = f"{status} | {status_override}"
        self._status_var.set(status)

    def _draw_marker(self, sx: float, sy: float, *, color: str, shape: str) -> None:
        r = 5
        if shape == "square":
            self._canvas.create_rectangle(sx - r, sy - r, sx + r, sy + r, fill=color, outline=MAP_BG_HEX)
        elif shape == "diamond":
            self._canvas.create_polygon(
                sx, sy - r - 1, sx + r + 1, sy, sx, sy + r + 1, sx - r - 1, sy, fill=color, outline=MAP_BG_HEX
            )
        elif shape == "triangle":
            self._canvas.create_polygon(
                sx, sy - r - 1, sx + r + 1, sy + r, sx - r - 1, sy + r, fill=color, outline=MAP_BG_HEX
            )
        else:
            self._canvas.create_oval(sx - r, sy - r, sx + r, sy + r, fill=color, outline=MAP_BG_HEX)


def _player_label(item: dict[str, Any]) -> str:
    name = item.get("label") or f"#{item.get('id')}"
    parts = [str(name)]
    if item.get("guild"):
        parts.append(f"[{item['guild']}]")
    if item.get("health") is not None:
        parts.append(f"hp:{item['health']:.0f}")
    if item.get("itemPower") is not None:
        parts.append(f"ip:{item['itemPower']:.0f}")
    return " ".join(parts)


def _mob_label(item: dict[str, Any]) -> str:
    name = item.get("type") or item.get("label") or f"mob#{item.get('id')}"
    if item.get("tier") is not None:
        return f"{name} T{item['tier']}"
    return str(name)


def _resource_label(item: dict[str, Any]) -> str:
    name = item.get("type") or f"res#{item.get('id')}"
    if item.get("tier") is not None:
        enchant = item.get("enchantment")
        return f"{name} T{item['tier']}.{enchant}" if enchant else f"{name} T{item['tier']}"
    return str(name)


def _chest_label(item: dict[str, Any]) -> str:
    name = item.get("type") or "chest"
    if item.get("rarity") is not None:
        return f"{name} r{item['rarity']}"
    return str(name)


def _object_label(item: dict[str, Any]) -> str:
    kind = item.get("kind") or "obj"
    obj_type = item.get("type")
    return f"{kind}:{obj_type}" if obj_type else str(kind)

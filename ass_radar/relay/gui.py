"""Tkinter radar viewer with ``DrawImageMap`` alignment and A* resource pathfinding."""

from __future__ import annotations

import math
import threading
import time
import traceback
import tkinter as tk
from collections.abc import Mapping
from pathlib import Path
from tkinter import ttk
from typing import Any, Callable

from PIL import ImageTk

from ass_radar.mobile_core import MARKET_WATCH
from ass_radar.relay.alert_sound import (
    DEFAULT_SOUND,
    DEFAULT_VOLUME,
    MAX_VOLUME,
    MIN_VOLUME,
    SOUND_CHOICES,
    SOUND_LABELS,
    clamp_volume,
    normalize_sound,
    play_alert,
)
from ass_radar.relay.casting import DEFAULT_ROTATION, CastSpec, CooldownTracker
from ass_radar.relay import defense as defense_rules
from ass_radar.relay.game_launcher import bring_game_to_front, launch_game
from ass_radar.relay.gamepad import VirtualXboxGamepad
from ass_radar.relay.market_feed import (
    MARKET_FEED,
    flips,
    format_flip_row,
    format_offer_row,
)
from ass_radar.relay.market_tab import MARKET_MIN_PROFIT_MIN, MarketTabMixin
from ass_radar.relay.map_alignment import (
    BASE_SCALE_PER_ZOOM,
    MAP_BG_HEX,
    DrawImageMapTransform,
    MapAlignmentManager,
    find_project_root,
)
from ass_radar.relay.node_priority import (
    DEFAULT_MIN_NODE_AMOUNT,
    MIN_NODE_AMOUNT_MAX,
    MIN_NODE_AMOUNT_MIN,
    MIN_NODE_AMOUNT_SETTING,
    NODE_ORDER_SETTING,
    PREFER_HIGHER_TIER_SETTING,
    NodeMemory,
    filter_nodes,
    min_node_amount_from_settings,
    node_order_from_settings,
    normalize_min_node_amount,
    normalize_node_order,
    pick_node,
    prefer_higher_tier_from_settings,
)
from ass_radar.relay.overlay import (
    DEFAULT_OVERLAY_OPACITY,
    DEFAULT_OVERLAY_SIZE,
    OVERLAY_SIZE_LABELS,
    OverlayAlert,
    OverlayState,
    RadarOverlay,
    build_overlay_controls,
    clamp_overlay_opacity,
    draw_route_line,
    normalize_overlay_size,
    overlay_settings,
    world_points,
)
from ass_radar.relay.phone_panel import (
    PANEL_PORT,
    PANEL_REPLIES,
    PhonePanel,
    normalize_panel_pin,
)
from ass_radar.relay.pathfinding import (
    MASK_STEP_PIXELS,
    ROUTE_MAX_EXPANDED,
    Grid,
    GridPoint,
    build_route_grid,
    compute_movement_step,
    grid_to_world,
    line_cells,
    nearest_walkable_cell,
    route_on_grid,
    world_to_grid,
)
from ass_radar.relay.run_log import append_log, crash_report_path
from ass_radar.relay.settings import load_settings, save_settings
from ass_radar.relay.ui_theme import (
    ACCENT,
    ACCENT_BRIGHT,
    AutoMoveButton,
    BG,
    BORDER,
    BORDER_SOFT,
    ChipButton,
    DANGER,
    FIELD_BG,
    FIELD_HOVER,
    FONT_MONO,
    FONT_SECTION,
    FONT_SUB,
    FONT_TINY,
    FONT_UI,
    HEADER_BG,
    HoverButton,
    PANEL_BG,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_PILL,
    RADIUS_SM,
    RADIUS_XL,
    RADIUS_XS,
    RAIL_BG,
    RoundedField,
    RoundedFrame,
    RoundedTabs,
    TEXT,
    TEXT_DIM,
    TEXT_FAINT,
    SUCCESS,
    ValueSlider,
    WARNING,
    apply_theme,
    blend_hex,
    brand_font,
    checkbox_icons,
)

LERP_ALPHA = 0.28
LERP_EPSILON = 0.01
POLL_INTERVAL_MS = 33
GAMEPAD_SNAPSHOT_TIMEOUT_SECONDS = 1.0
GATHER_CLUSTER_RADIUS = 1.0
GATHER_VICINITY_RADIUS = 4.0
GATHER_CONFIRM_SECONDS = 0.7
GATHER_MAX_PRESSES = 12
# The walk can stop outside the reach of a node: the arrival radius of the last
# path cell is measured to that cell, not to the node. Short correction steps
# walk the character into the gather reach before the key is sent. The try limit
# stops a blocked node from looping forever.
GATHER_CORRECTION_SECONDS = 0.2
GATHER_CORRECTION_SPEED = 1.0
GATHER_CORRECTION_TRIES = 8
GATHER_SETTLE_SECONDS = 0.15
# One press can take only part of a node, and a press can land on a neighbour.
# The gather keeps pressing while the node keeps its charges. The limits stop a
# node that keeps its charges but gives nothing.
GATHER_RETRY_SECONDS = 4.0
# The feed gives no harvest-start id. The bot reads the harvested node id
# from the charge change of the nodes around the selected one. When another
# node is harvested, it presses the selected node again after this cooldown.
GATHER_WRONG_RETRY_SECONDS = 4.0
GATHER_WRONG_MAX_RETRIES = 5
GATHER_MAX_DRY_PRESSES = 4
GATHER_MAX_SECONDS = 120.0
ARRIVAL_PRESS_DELAY_SECONDS = 0.5
POST_GATHER_DELAY_SECONDS = 0.5
PREPATH_REUSE_CELLS = 2.0
GRID_MAX_SIZE = 200
MAX_HEIGHT_PADDING = 8
# One route cell covers ``ROUTE_GRID_STEP`` height-mask pixels. The search stops
# after ``ROUTE_MAX_EXPANDED`` cells, so a poll is never held for long.
ROUTE_GRID_STEP = MASK_STEP_PIXELS
# Avoid mobs: a route cell near a mob gets a high extra cost, so the route
# goes around the mob when an open detour exists and still reaches a node that
# sits next to one. The route is recomputed when a nearby mob moves, at most
# once per MOB_REPATH_SECONDS.
MOB_AVOID_RADIUS_CELLS = 3.0
MOB_AVOID_PENALTY = 12.0
MOB_REPATH_SECONDS = 1.0
NO_ROUTE_STATUS = "No walkable path to target"
NO_MASK_STATUS = "No walk mask for this zone"
FINAL_APPROACH_CELLS = 2.0
ARRIVAL_RADIUS_CELLS = 0.4
GATHER_REACH_CELLS = 2.0 * ARRIVAL_RADIUS_CELLS
WAYPOINT_RADIUS_CELLS = 0.6
SLOW_RADIUS_CELLS = 1.2
MIN_APPROACH_SPEED = 0.6
APPROACH_STALL_SECONDS = 0.8
NO_PROGRESS_SECONDS = 3.0
NO_PROGRESS_EPSILON_CELLS = 0.15
UNREACHABLE_RETRY_SECONDS = 45.0
RESOURCE_FILTERS = ("all", "fiber", "hide", "log", "ore", "rock")
COLOR_PLAYER = "#FB7185"
COLOR_MOB = "#FDBA74"
COLOR_RESOURCE = "#C084FC"
COLOR_CHEST = "#F0ABFC"
COLOR_OBJECT = "#A5B4FC"
RESOURCE_TYPES = ("fiber", "hide", "log", "ore", "rock")
TIER_VALUES = tuple(range(1, 9))
# Enchantment chips: 0 is the base node, 1 to 3 are T4.1, T4.2 and T4.3.
ENCHANT_VALUES = (0, 1, 2, 3)
GAMEPAD_CREATE_TRIES = 2
GAMEPAD_CREATE_RETRY_SECONDS = 0.4
# How long the pad holds a spell button, and the gap after its release.
# The cast-time field is a separate wait until the next cast.
CAST_HOLD_SECONDS = 0.25
CAST_SPACING_SECONDS = 0.15
# Player proximity alert: range in map units, bell repeat and header flash speed.
PLAYER_ALERT_RANGE_DEFAULT = 60.0
PLAYER_ALERT_RANGE_MIN = 5.0
PLAYER_ALERT_RANGE_MAX = 500.0
PLAYER_ALERT_BELL_SECONDS = 5.0
PLAYER_ALERT_BLINK_SECONDS = 0.4
# Rare alert: a tier 7 or 8 node, or a mob with the word "boss" in its label,
# rings the bell once and flashes the header border like the player alert.
RARE_NODE_MIN_TIER = 7
RARE_ALERT_FLASH_SECONDS = 2.0
RARE_ALERT_MEMORY_SECONDS = 600.0
RARE_ALERT_MAX_REMEMBERED = 1000
# The walk speed is not measured yet (see TODO.md), so the time to the target
# uses this rough value in map units per second.
WALK_UNITS_PER_SECOND = 8.0
# The items-per-hour card waits one minute, so a short session shows no rate.
SESSION_RATE_MIN_SECONDS = 60.0
# The game client can take a while to boot. The Start game button stays
# disabled until the radar feed is live, or until this wait ends.
GAME_START_TIMEOUT_SECONDS = 60.0
# A fight dismounts the character. The bot records the spot where this
# happened, walks back when the fight ends, presses the interact key, and waits
# for the mount flag. The tries and the return time are limited so a lost mount
# does not block the route.
MOUNT_WAIT_SECONDS = 2.0
MOUNT_MAX_TRIES = 3
MOUNT_REACH_CELLS = 1.5
MOUNT_RETURN_TIMEOUT_SECONDS = 20.0
MOUNT_LOSS_GRACE_SECONDS = 10.0
# A walk needs the mount. While the feed says the character is on foot, the
# stick is held, the mount key (right bumper) is pressed with the same timing
# as the return path, and the walk waits. After two presses it keeps retrying
# and shows the waiting status, so it never walks on foot.
MOUNT_WALK_WAIT_SECONDS = 3.0
MOUNT_WALK_PRESS_TRIES = 2
# The radar keeps ``underAttack`` set for a few seconds after the last damage
# event. The raw flag alone then makes the next mob look engaged, and the bot
# casts at a mob that did not attack it. The bot tracks the fight itself: it
# starts on that flag and ends at once when the mob that attacked leaves the
# feed, is dead, leaves the alert range, or when the health stays normal for
# this time. The flag must drop, or a new hit must take the health down, before
# a later mob starts a new fight.
FIGHT_FULL_HEALTH_SECONDS = 2.0
# The dismount ability presses LT once at a node where the character is
# attacked. The dismount cooldown is the wait from the dismount to the press,
# and the ability cooldown is the shortest gap between two presses.
DISMOUNT_COOLDOWN_SECONDS = 5.0
DISMOUNT_COOLDOWN_MAX = 30.0
ABILITY_COOLDOWN_MAX = 120.0
# After the LT press, the bot sends no other key for this time, so the
# dismount finishes before the next walk, gather press, spell or mount key.
ABILITY_PRESS_HOLD_SECONDS = 2.0
# Auto defense: under attack while gathering, stop the harvest and the route,
# fight the attacker, then go back to the same node and gather it again. It is
# off by default, like the other combat switches. The retreat rule runs when
# health falls below the saved percent, or when two or more enemies hit you.
AUTO_DEFENSE_DEFAULT = False
RETREAT_HEALTH_PERCENT_DEFAULT = 30
RETREAT_HEALTH_PERCENT_MIN = 5
RETREAT_HEALTH_PERCENT_MAX = 90
DEFENSE_MULTI_ATTACKERS = 2
# An attacker that has not hit the character for this long is treated as gone,
# even when no clear end-of-attack event arrives.
DEFENSE_ATTACKER_HIT_TTL_SECONDS = 3.0
# A heal potion is used at this health percent when a potion button is set.
DEFENSE_POTION_HEALTH_PERCENT = 45.0
DEFENSE_POTION_COOLDOWN_SECONDS = 20.0
# A mounted character cannot cast. Auto defense presses the mount/dismount key
# and waits this long for the feed to show not mounted before it carries on.
DEFENSE_DISMOUNT_TIMEOUT_SECONDS = 1.5
# Retreat stays on for a short time once it starts, then waits a short
# cooldown before it can start again. This stops the stick from flipping
# between retreat and fight on every tick.
DEFENSE_RETREAT_HOLD_SECONDS = 1.0
DEFENSE_RETREAT_COOLDOWN_SECONDS = 1.5
# The window keeps at least the size the app already enforced. A saved size or
# position outside the screen is corrected at start, so the window is never
# lost or tiny.
WINDOW_MIN_WIDTH = 980
WINDOW_MIN_HEIGHT = 680
WINDOW_MAX_WIDTH = 1280
WINDOW_MAX_HEIGHT = 920
# Combat presets: a short name for one saved set of spell settings.
PRESET_NAME_MAX_LENGTH = 40
MAX_PRESETS = 50
# The settings rail is grouped into blocks so it stays readable. A block holds
# whole sections, and a click on its heading opens or closes it. The open state
# is saved under ``rail_blocks``. ``True`` means open on a first start.
RAIL_BLOCKS: tuple[tuple[str, str, bool], ...] = (
    ("map", "MAP", True),
    ("radar", "RADAR", True),
    ("overlay", "OVERLAY", False),
)
# The sections of the rail, in the order they show, with their block. These are
# the settings used while playing.
RAIL_SECTIONS: tuple[tuple[str, str], ...] = (
    ("map", "VIEW"),
    ("map", "LAYERS"),
    ("radar", "RESOURCE FILTER"),
    ("radar", "TIERS"),
    ("radar", "RADAR FILTER"),
    ("overlay", "OVERLAY"),
)
# The cards of the SETTINGS tab, in the order they show. The RESOURCE FILTER
# card holds the two controls of that section that are not used while playing.
SETTINGS_SECTIONS: tuple[str, ...] = (
    "RESOURCE FILTER",
    "LEGEND",
    "AUTO MOVE",
    "ALERTS",
    "SOUND",
    "LOG",
    "PHONE PANEL",
)
RAIL_BLOCKS_SETTING = "rail_blocks"
RAIL_OPEN_MARK = "▾"
RAIL_CLOSED_MARK = "▸"
# The MARKET card redraws at most twice a second, and only while its switch is
# on and the card is open.
MARKET_WATCH_REDRAW_MS = 500
# The FLIPS card shows the best rows first, and at most this many.
MAX_FLIP_ROWS = 100
MARKET_TAX_MIN = 4
MARKET_TAX_MAX = 8
MARKET_TAX_DEFAULT = 8
MARKET_PREMIUM_TAX = 4
MARKET_MIN_PROFIT_MAX = 10_000_000
MARKET_MIN_PROFIT_STEP = 10_000


def _rounded_rect_points(
    x1: float, y1: float, x2: float, y2: float, radius: int, steps: int = 6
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


class RadarGui(MarketTabMixin):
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
        game_path: Path | None = None,
        mask_padding: int = 0,
        on_movement_step: Callable[[list[str], dict[str, Any] | None, bool], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._latest_snapshot: dict[str, Any] | None = None
        self._status_override: str | None = None
        self._dirty = True
        self._overview_signature: tuple[tuple[int, int], ...] | None = None
        self._session_started_at = time.monotonic()
        self._session_items = 0
        self._session_inventory: dict[int, int] | None = None

        self._map_alignment = MapAlignmentManager(root_dir=root_dir)
        self._item_names = _load_item_names(find_project_root(root_dir))
        self._mask_override = mask_path
        self._game_path = game_path
        self._game_start_button: HoverButton | None = None
        self._game_starting_at: float | None = None
        self._game_process: Any = None
        self._mask_padding = max(0, int(mask_padding))
        self._on_movement_step = on_movement_step
        self._settings = load_settings()
        self._saved_window = self._settings.get("window")
        self._settings_save_after: str | None = None
        self._spells: list[CastSpec] = list(DEFAULT_ROTATION)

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
        self._grid_step = ROUTE_GRID_STEP
        self._grid_zone_key: tuple[Any, ...] | None = None
        # True when the zone has no height mask, so the route is the straight line.
        self._mask_missing = False
        # The missing-mask status is told once per zone, not on every poll.
        self._mask_notice_shown = False
        self._selected_resource_id: Any = None
        self._target_resource: dict[str, Any] | None = None
        # A clicked map point is one walk trip, not part of the gather route.
        self._walk_point: tuple[float, float] | None = None
        self._path_goal_grid: GridPoint | None = None
        self._waypoints: list[GridPoint] = []
        # True when the route is the straight line, not a grid route.
        self._route_direct = False
        self._active_dirs: list[str] = []
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at: float | None = None
        self._active_speed = 1.0
        self._auto_move_enabled = False
        self._auto_move_phase = "travel"
        self._virtual_gamepad: VirtualXboxGamepad | None = None
        self._pulse_phase = 0.0
        self._brand_mark: tk.Canvas | None = None
        self._canvas_has_player = False
        self._feed_state = ""
        self._feed_dot: tk.Canvas | None = None
        self._feed_badge: tk.Frame | None = None
        self._feed_label: tk.Label | None = None
        self._alert_badge: tk.Frame | None = None
        self._alert_dot: tk.Canvas | None = None
        self._alert_label: tk.Label | None = None
        self._header_border: tk.Frame | None = None
        self._player_alert_active = False
        self._player_alert_shown = -1
        self._player_alert_lit = False
        self._player_alert_last_bell: float | None = None
        self._player_alert_last_blink = 0.0
        self._rare_alert_ids: dict[tuple[Any, Any], float] = {}
        self._rare_alert_started_at: float | None = None
        self._last_action = "start"
        self._logged_target_id: Any = None
        self._last_snapshot_received_at: float | None = None
        self._gather_target: dict[str, Any] | None = None
        self._gather_cluster_ids: set[Any] = set()
        self._gather_vicinity_ids: set[Any] = set()
        self._gather_presses = 0
        self._gather_corrections = 0
        self._gather_press_pending = False
        self._gather_dry_presses = 0
        self._gather_started_at: float | None = None
        self._gather_amount: int | None = None
        self._gather_last_progress_at: float | None = None
        self._gather_next_press_at: float | None = None
        self._gather_inventory: dict[int, int] = {}
        self._gather_last_item_at: float | None = None
        self._gather_last_press_at: float | None = None
        self._gather_nearby_amounts: dict[Any, int | None] = {}
        self._gather_harvested_id: Any = None
        self._gather_selected_started = False
        self._gather_wrong_retries = 0
        self._gather_wrong_next_at: float | None = None
        self._gather_check_logged: tuple[Any, Any, bool, bool] | None = None
        self._prepath_target: dict[str, Any] | None = None
        self._prepath_waypoints: list[GridPoint] = []
        self._prepath_goal_grid: GridPoint | None = None
        self._prepath_start_grid: GridPoint | None = None
        self._prepath_direct = False
        self._remount_deadline: float | None = None
        self._under_attack_alert_active = False
        self._combat_pause_active = False
        self._gather_resume_needed = False
        self._combat_cooldowns = CooldownTracker()
        self._cast_spec: CastSpec | None = None
        self._cast_release_at: float | None = None
        self._cast_confirmed = False
        self._next_action_at = 0.0
        self._unreachable_ids: dict[Any, float] = {}
        # Nodes with no walkable route. They are not picked again this session.
        self._no_route_ids: set[Any] = set()
        # Smart node pick memory: recent picked or finished nodes, and places
        # where defense started or the character died.
        self._node_memory = NodeMemory()
        # Avoid mobs: the mob cells that shaped the current route, and the last
        # time a moving mob made the route change.
        self._route_mob_signature: tuple[GridPoint, ...] | None = None
        self._route_mob_repath_at: float | None = None
        self._progress_target_id: Any = None
        self._last_progress_position: tuple[float, float] | None = None
        self._last_progress_at: float | None = None
        self._last_mounted: bool | None = None
        # True after the character lost its mount, until it is mounted again.
        # The walk guard then waits for the mount even if the feed has no flag.
        self._mount_lost = False
        self._mount_lost_position: tuple[float, float] | None = None
        self._mount_returning = False
        self._mount_return_waypoints: list[tuple[float, float]] = []
        self._mount_attempts = 0
        self._mount_press_at: float | None = None
        self._mount_return_started_at: float | None = None
        self._combat_ended_at: float | None = None
        # The fight state is the bot's own: the raw ``underAttack`` flag stays
        # set after a fight, so it cannot say when a fight is over.
        self._fight_active = False
        self._fight_target_id: Any = None
        self._fight_full_health_at: float | None = None
        self._fight_flag_latched = False
        self._fight_last_health: float | None = None
        # The dismount ability: one LT press at a node where the character is
        # attacked. The press belongs to one node id, so leaving the node early
        # drops the press and it never lands at the next node.
        self._ability_node_id: Any = None
        self._ability_attacked = False
        self._ability_pressed = False
        self._ability_ready_at: float | None = None
        self._ability_last_press_at: float | None = None
        self._ability_hold_until: float | None = None
        # Auto defense state: the node to return to, the current target and
        # the retreat flag. A new fight starts from clean state.
        self._defense_active = False
        self._defense_retreating = False
        self._defense_node: dict[str, Any] | None = None
        self._defense_target_id: Any = None
        self._defense_target_kind: str | None = None
        self._defense_potion_at: float | None = None
        self._defense_last_harvest_cancel_ms: int | None = None
        self._defense_resume_node_id: Any = None
        self._defense_status_text: str | None = None
        self._defense_dismounting = False
        self._defense_dismount_started_at: float | None = None
        self._defense_dismount_assumed = False
        self._defense_dismounted_by_defense = False
        self._defense_retreat_until: float | None = None
        self._defense_retreat_cooldown_until: float | None = None
        self._defense_retreat_kind: str | None = None
        self._defense_retreat_reason: str = ""
        self._defense_retreat_dirs: list[str] = []
        # The walk guard: True means the character may walk now.
        self._walk_mount_ok = True
        self._walk_mount_presses = 0
        self._walk_mount_press_at: float | None = None

        self._root = tk.Tk()
        self._root.title(title)
        screen_width = self._root.winfo_screenwidth()
        screen_height = self._root.winfo_screenheight()
        window_width = min(WINDOW_MAX_WIDTH, max(1000, int(screen_width * 0.86)))
        window_height = min(WINDOW_MAX_HEIGHT, max(700, int(screen_height * 0.86)))
        width, height, pos_x, pos_y = _safe_window_geometry(
            self._saved_window, screen_width, screen_height, window_width, window_height
        )
        if pos_x is None or pos_y is None:
            self._root.geometry(f"{width}x{height}")
        else:
            self._root.geometry(f"{width}x{height}+{pos_x}+{pos_y}")
        self._root.minsize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        self._root.configure(bg=BG)

        self._show_map_background = tk.BooleanVar(value=bool(show_map_background))
        self._show_height_mask = tk.BooleanVar(value=bool(show_height_mask))
        self._height_padding = tk.IntVar(value=max(0, min(MAX_HEIGHT_PADDING, self._mask_padding)))
        self._show_players = tk.BooleanVar(value=True)
        self._show_mobs = tk.BooleanVar(value=True)
        self._show_resources = tk.BooleanVar(value=True)
        self._show_chests = tk.BooleanVar(value=True)
        self._show_objects = tk.BooleanVar(value=True)
        self._show_labels = tk.BooleanVar(value=True)
        self._path_to_resource = tk.BooleanVar(value=True)
        self._require_mount_to_walk = tk.BooleanVar(value=True)
        self._avoid_mobs = tk.BooleanVar(value=False)
        self._combat_casting_enabled = tk.BooleanVar(value=False)
        self._dismount_ability_enabled = tk.BooleanVar(value=False)
        self._dismount_cooldown = tk.StringVar(
            value=f"{DISMOUNT_COOLDOWN_SECONDS:.1f}"
        )
        self._ability_cooldown = tk.StringVar(value="0.0")
        self._auto_defense_enabled = tk.BooleanVar(value=AUTO_DEFENSE_DEFAULT)
        self._retreat_health_percent = tk.StringVar(
            value=str(RETREAT_HEALTH_PERCENT_DEFAULT)
        )
        self._heal_potion_button = tk.StringVar(value="off")
        self._interrupt_spell = tk.StringVar(
            value=defense_rules.DEFAULT_INTERRUPT_SPELL
        )
        self._player_alert_enabled = tk.BooleanVar(value=True)
        self._rare_alert_enabled = tk.BooleanVar(value=False)
        self._debug_log_enabled = tk.BooleanVar(value=True)
        # The market watch is a debug aid, off by default and saved under
        # ``market_watch``. Its card starts closed.
        self._market_watch_enabled = tk.BooleanVar(value=False)
        self._market_tax = tk.IntVar(value=MARKET_TAX_DEFAULT)
        self._market_min_profit = tk.IntVar(value=MARKET_MIN_PROFIT_MIN)
        self._market_premium = tk.BooleanVar(value=False)
        self._market_text: tk.Text | None = None
        self._market_summary_text: tk.Text | None = None
        self._market_offers_text: tk.Text | None = None
        self._market_card_body: tk.Frame | None = None
        self._market_card_chevron: tk.Label | None = None
        self._market_card_open = False
        self._market_tick_after: str | None = None
        self._market_lines_shown: tuple[str, ...] = ()
        self._market_summary_shown: tuple[str, ...] = ()
        self._market_offers_shown: tuple[str, ...] = ()
        self._flips_text: tk.Text | None = None
        self._flips_card_body: tk.Frame | None = None
        self._flips_card_chevron: tk.Label | None = None
        self._flips_card_open = False
        self._flips_shown: tuple[str, ...] = ()
        self._market_watch_was_on = False
        self._init_market_tab_state()
        self._sound_var = tk.StringVar(value=SOUND_LABELS[DEFAULT_SOUND])
        self._sound_volume = tk.DoubleVar(value=float(DEFAULT_VOLUME))
        self._sound_muted = tk.BooleanVar(value=False)
        self._player_alert_range = tk.DoubleVar(value=PLAYER_ALERT_RANGE_DEFAULT)
        # The phone panel is off by default and saved under ``phone_panel``.
        self._phone_panel: PhonePanel | None = None
        self._phone_panel_on = tk.BooleanVar(value=False)
        self._phone_panel_pin = tk.StringVar(value="")
        self._panel_pin = ""
        self._panel_url = tk.StringVar(value="Off")
        self._panel_state: dict[str, Any] = {
            "status": "waiting for radar packets",
            "session": "0 s",
            "rate": "\u2014",
            "players": 0,
            "auto_move": False,
            "overlay": False,
            "player_alert": True,
            "rare_alert": False,
            "require_mount": True,
        }
        # The overlay is off by default and saved under the ``overlay`` key.
        self._overlay_enabled = tk.BooleanVar(value=False)
        self._overlay_size = tk.StringVar(
            value=OVERLAY_SIZE_LABELS[DEFAULT_OVERLAY_SIZE]
        )
        self._overlay_opacity = tk.DoubleVar(value=float(DEFAULT_OVERLAY_OPACITY))
        self._overlay_settings = overlay_settings({})
        self._overlay: RadarOverlay | None = None
        self._overlay_rare_text = ""
        self._rail_block_open = _rail_block_state({})
        self._resource_filter = tk.StringVar(value="all")
        self._node_order_var = tk.StringVar(value="")
        # The tier switch is off by default and saved under ``prefer_higher_tier``.
        self._prefer_higher_tier = tk.BooleanVar(value=False)
        # A node at or below this charge count is not picked. Saved under
        # ``min_node_amount``.
        self._min_node_amount = tk.IntVar(value=DEFAULT_MIN_NODE_AMOUNT)
        self._tier_vars: dict[str, dict[int, tk.BooleanVar]] = {
            resource_type: {tier: tk.BooleanVar(value=False) for tier in TIER_VALUES}
            for resource_type in RESOURCE_TYPES
        }
        self._enchant_vars: dict[int, tk.BooleanVar] = {
            value: tk.BooleanVar(value=False) for value in ENCHANT_VALUES
        }
        # The radar filter hides markers; it never changes the auto move choice.
        self._display_tier_vars: dict[str, dict[int, tk.BooleanVar]] = {
            resource_type: {tier: tk.BooleanVar(value=False) for tier in TIER_VALUES}
            for resource_type in RESOURCE_TYPES
        }
        self._display_enchant_vars: dict[int, tk.BooleanVar] = {
            value: tk.BooleanVar(value=False) for value in ENCHANT_VALUES
        }
        self._zoom_var = tk.DoubleVar(value=max(0.1, min(6.0, float(initial_zoom))))
        self._status_var = tk.StringVar(value="Waiting for radar packets...")
        self._presets: dict[str, dict[str, Any]] = {}
        self._preset_name = tk.StringVar(value="")
        self._preset_choice = tk.StringVar(value="")

        self._apply_settings()
        self._build_ui()
        if self._overlay_settings.enabled:
            self._overlay_enabled.set(True)
            self._start_overlay()
        if self._phone_panel_on.get():
            self._start_phone_panel()
        self._sync_market_watch()
        self._root.after(60, self._animate_ui)

    def _build_ui(self) -> None:
        apply_theme(self._root)
        self._build_header()
        self._build_status_bar()
        self._root.bind("<Configure>", self._on_window_configured)

        body = tk.Frame(self._root, bg=BG)
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self._notebook = RoundedTabs(body, bg=BG)
        self._notebook.pack(fill=tk.BOTH, expand=True)

        radar_tab = self._notebook.add("Radar")
        self._build_rail(radar_tab)
        self._build_canvas_panel(radar_tab)

        overview_tab = self._notebook.add("Overview")
        self._build_overview(overview_tab)

        combat_tab = self._notebook.add("Combat")
        self._build_combat(combat_tab)

        market_tab = self._notebook.add("MARKET")
        self._build_market_tab(market_tab)

        settings_tab = self._notebook.add("Settings")
        self._build_settings_tab(settings_tab)

        self._root.bind("<Escape>", self._on_escape_key)

    def _build_header(self) -> None:
        header = tk.Frame(self._root, bg=HEADER_BG, height=72)
        header.pack(side=tk.TOP, fill=tk.X)
        header.pack_propagate(False)
        self._header_border = tk.Frame(self._root, bg=BORDER_SOFT, height=1)
        self._header_border.pack(side=tk.TOP, fill=tk.X)

        mark = tk.Canvas(header, width=34, height=34, bg=HEADER_BG, highlightthickness=0, bd=0)
        mark.pack(side=tk.LEFT, padx=(22, 12))
        points: list[float] = []
        for index in range(6):
            angle = math.radians(60 * index - 90)
            points.extend((17.0 + 14.0 * math.cos(angle), 17.0 + 14.0 * math.sin(angle)))
        mark.create_polygon(*points, fill="#1B0A23", outline=ACCENT, width=1)
        mark.create_oval(12, 12, 22, 22, fill=ACCENT, outline="", tags="core")
        self._brand_mark = mark

        titles = tk.Frame(header, bg=HEADER_BG)
        titles.pack(side=tk.LEFT)
        tk.Label(
            titles, text="ASS RADAR", bg=HEADER_BG, fg=TEXT, font=brand_font(self._root)
        ).pack(anchor="w")
        tk.Label(
            titles,
            text="Live resource tracking",
            bg=HEADER_BG,
            fg=TEXT_FAINT,
            font=FONT_SUB,
        ).pack(anchor="w")

        self._game_start_button = HoverButton(
            header,
            text="Start game",
            command=self.start_game,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            padx=16,
            pady=8,
        )
        self._game_start_button.pack(side=tk.RIGHT, padx=(0, 22))

        self._feed_badge = RoundedFrame(
            header, fill=FIELD_BG, border=BORDER, radius=RADIUS_PILL
        )
        self._feed_badge.pack(side=tk.RIGHT, padx=(0, 18))
        self._feed_dot = tk.Canvas(
            self._feed_badge, width=8, height=8, bg=FIELD_BG, highlightthickness=0, bd=0
        )
        self._feed_dot.pack(side=tk.LEFT, padx=(10, 7), pady=8)
        self._feed_dot.create_oval(0, 0, 8, 8, fill=WARNING, outline="")
        self._feed_label = tk.Label(
            self._feed_badge,
            text="RADAR WAITING",
            bg=FIELD_BG,
            fg=WARNING,
            font=FONT_SUB,
        )
        self._feed_label.pack(side=tk.LEFT, padx=(0, 10), pady=8)

        # The player alert badge stays hidden until a player is in range.
        self._alert_badge = RoundedFrame(
            header,
            fill=FIELD_BG,
            border=blend_hex(DANGER, HEADER_BG, 0.55),
            radius=RADIUS_PILL,
        )
        self._alert_dot = tk.Canvas(
            self._alert_badge, width=8, height=8, bg=FIELD_BG, highlightthickness=0, bd=0
        )
        self._alert_dot.pack(side=tk.LEFT, padx=(10, 7), pady=8)
        self._alert_dot.create_oval(0, 0, 8, 8, fill=DANGER, outline="")
        self._alert_label = tk.Label(
            self._alert_badge,
            text="PLAYER NEAR",
            bg=FIELD_BG,
            fg=DANGER,
            font=FONT_SUB,
        )
        self._alert_label.pack(side=tk.LEFT, padx=(0, 10), pady=8)

    def _build_status_bar(self) -> None:
        bar = tk.Frame(self._root, bg=HEADER_BG, height=34)
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        bar.pack_propagate(False)
        tk.Frame(self._root, bg=BORDER_SOFT, height=1).pack(side=tk.BOTTOM, fill=tk.X)

        dot = tk.Canvas(bar, width=6, height=6, bg=HEADER_BG, highlightthickness=0, bd=0)
        dot.pack(side=tk.LEFT, padx=(22, 9))
        dot.create_oval(0, 0, 6, 6, fill=ACCENT, outline="")
        tk.Label(
            bar,
            textvariable=self._status_var,
            bg=HEADER_BG,
            fg=TEXT_DIM,
            font=FONT_MONO,
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 22))

    def _build_overview(self, parent: tk.Misc) -> None:
        """Build the gathered totals tab."""
        page = tk.Frame(parent, bg=BG)
        page.pack(fill=tk.BOTH, expand=True, padx=22, pady=(16, 18))

        head = tk.Frame(page, bg=BG)
        head.pack(fill=tk.X)
        HoverButton(
            head,
            text="Reset session",
            command=self._reset_session,
            bg=FIELD_BG,
            fg=TEXT_DIM,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT)
        tk.Label(
            head, text="Gathered", bg=BG, fg=TEXT, font=("Segoe UI Semibold", 16)
        ).pack(anchor="w")
        tk.Label(
            head,
            text="Totals since the relay started",
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_SUB,
        ).pack(anchor="w", pady=(3, 0))

        cards = tk.Frame(page, bg=BG)
        cards.pack(fill=tk.X, pady=(16, 10))
        self._overview_total_var = self._overview_card(cards, "ITEMS GATHERED")
        self._overview_types_var = self._overview_card(cards, "ITEM TYPES")
        self._overview_top_var = self._overview_card(cards, "TOP ITEM", small=True, last=True)
        self._overview_top_var.set("—")

        session_cards = tk.Frame(page, bg=BG)
        session_cards.pack(fill=tk.X, pady=(0, 6))
        self._overview_session_var = self._overview_card(session_cards, "SESSION TIME")
        self._overview_session_count_var = self._overview_card(
            session_cards, "SESSION ITEMS"
        )
        self._overview_rate_var = self._overview_card(
            session_cards, "ITEMS / HOUR", last=True
        )
        self._overview_rate_var.set("—")
        tk.Label(
            page,
            text="The session starts when the window opens or after you press Reset session.",
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(anchor="w", pady=(0, 12))

        families = tk.Frame(page, bg=BG)
        families.pack(fill=tk.X, pady=(0, 14))
        self._family_vars: dict[str, tk.StringVar] = {}
        for index, name in enumerate(RESOURCE_TYPES):
            self._family_vars[name] = self._overview_card(
                families, name.upper(), last=index == len(RESOURCE_TYPES) - 1
            )

        table = RoundedFrame(
            page, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        table.pack(fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(table, orient="vertical", style="Dark.Vertical.TScrollbar")
        self._overview_tree = ttk.Treeview(
            table,
            columns=("item", "tier", "amount", "share"),
            show="headings",
            style="Overview.Treeview",
            yscrollcommand=scrollbar.set,
        )
        scrollbar.configure(command=self._overview_tree.yview)
        self._overview_tree.heading("item", text="ITEM", anchor="w")
        self._overview_tree.heading("tier", text="TIER", anchor="center")
        self._overview_tree.heading("amount", text="AMOUNT", anchor="e")
        self._overview_tree.heading("share", text="SHARE", anchor="w")
        self._overview_tree.column("item", anchor="w", width=360, minwidth=180, stretch=True)
        self._overview_tree.column("tier", anchor="center", width=70, minwidth=50, stretch=False)
        self._overview_tree.column("amount", anchor="e", width=110, minwidth=80, stretch=False)
        self._overview_tree.column("share", anchor="w", width=220, minwidth=120, stretch=True)
        self._overview_tree.tag_configure("even", background=PANEL_BG, foreground=TEXT)
        self._overview_tree.tag_configure("odd", background=FIELD_BG, foreground=TEXT)
        self._overview_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0), pady=6)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 6), pady=6)

        self._overview_empty = tk.Label(
            page,
            text="No items yet. Gather or loot something.",
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
        )
        self._overview_empty.pack(anchor="w", pady=(10, 0))

    def _overview_card(
        self, parent: tk.Misc, caption: str, *, small: bool = False, last: bool = False
    ) -> tk.StringVar:
        card = RoundedFrame(parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG)
        card.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 0 if last else 10))
        tk.Label(
            card, text=caption, bg=PANEL_BG, fg=TEXT_FAINT, font=FONT_SECTION
        ).pack(anchor="w", padx=14, pady=(9, 0))
        value = tk.StringVar(value="0")
        tk.Label(
            card,
            textvariable=value,
            bg=PANEL_BG,
            fg=TEXT,
            font=("Consolas", 12 if small else 21),
            anchor="w",
        ).pack(anchor="w", padx=14, pady=(2, 9))
        return value

    def _refresh_overview(self, snapshot: dict[str, Any]) -> None:
        """Update the gathered totals when the inventory changes."""
        inventory = snapshot.get("inventory") or []
        amounts = _inventory_amounts(snapshot)
        if self._session_inventory is not None:
            self._session_items += sum(
                max(0, amount - self._session_inventory.get(item_id, 0))
                for item_id, amount in amounts.items()
            )
        self._session_inventory = amounts
        signature = tuple(sorted(amounts.items()))
        if signature == self._overview_signature:
            return
        self._overview_signature = signature
        tree = self._overview_tree
        for item in tree.get_children():
            tree.delete(item)
        rows = sorted(inventory, key=lambda entry: int(entry.get("amount", 0)), reverse=True)
        total = sum(int(entry.get("amount", 0)) for entry in rows)
        families = {name: 0 for name in RESOURCE_TYPES}
        for index, entry in enumerate(rows):
            label = _inventory_label(entry, self._item_names)
            amount = int(entry.get("amount", 0))
            family = _item_family(label)
            if family in families:
                families[family] += amount
            share = amount / total if total else 0.0
            tree.insert(
                "",
                "end",
                values=(label, _item_tier(label), f"{amount:,}", _share_bar(share)),
                tags=("even" if index % 2 == 0 else "odd",),
            )
        self._overview_total_var.set(f"{total:,}")
        self._overview_types_var.set(f"{len(rows):,}")
        self._overview_top_var.set(_inventory_label(rows[0], self._item_names) if rows else "—")
        for name, variable in self._family_vars.items():
            variable.set(f"{families[name]:,}")
        self._overview_empty.configure(
            text="" if rows else "No items yet. Gather or loot something."
        )

    def _reset_session(self) -> None:
        """Start the session timer and the session item count again."""
        self._session_started_at = time.monotonic()
        self._session_items = 0
        self._update_session_cards()

    def _update_session_cards(self) -> None:
        """Show the time and the item rate of the current session."""
        seconds = max(0.0, time.monotonic() - self._session_started_at)
        self._overview_session_var.set(_session_time_text(seconds))
        self._overview_session_count_var.set(f"{self._session_items:,}")
        self._overview_rate_var.set(_session_rate_text(self._session_items, seconds))

    def _build_combat(self, parent: tk.Misc) -> None:
        """Build the combat tab with one timer row for each spell."""
        page = tk.Frame(parent, bg=BG)
        page.pack(fill=tk.BOTH, expand=True, padx=22, pady=(16, 18))

        head = tk.Frame(page, bg=BG)
        head.pack(fill=tk.X)
        tk.Label(
            head, text="Combat casting", bg=BG, fg=TEXT, font=("Segoe UI Semibold", 16)
        ).pack(anchor="w")
        tk.Label(
            head,
            text=(
                "Timers are local estimates. Auto defense uses the real cooldowns "
                "and energy from the feed when the game sends them."
            ),
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_SUB,
        ).pack(anchor="w", pady=(3, 0))

        self._check_button(
            page,
            "Cooldown-aware casting",
            self._combat_casting_enabled,
            self._on_combat_setting_changed,
        ).pack(anchor="w", pady=(14, 10))

        table = RoundedFrame(
            page, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        table.pack(fill=tk.X)
        for column, label in enumerate(
            (
                "SPELL",
                "BUTTON",
                "ON",
                "COOLDOWN (S)",
                "NEXT CAST (S)",
                "CONFIRM",
            )
        ):
            tk.Label(
                table,
                text=label,
                bg=PANEL_BG,
                fg=TEXT_FAINT,
                font=FONT_SECTION,
                anchor="w",
            ).grid(row=0, column=column, sticky="w", padx=(14, 10), pady=(10, 6))
        table.columnconfigure(0, minsize=160)
        table.columnconfigure(3, minsize=110)
        table.columnconfigure(4, minsize=110)

        self._spell_enabled_vars: dict[str, tk.BooleanVar] = {}
        self._spell_cooldown_vars: dict[str, tk.StringVar] = {}
        self._spell_cast_vars: dict[str, tk.StringVar] = {}
        self._spell_confirm_vars: dict[str, tk.BooleanVar] = {}
        for index, spec in enumerate(self._spells):
            row = index + 1
            tk.Label(
                table,
                text=spec.name.replace("_", " ").upper(),
                bg=PANEL_BG,
                fg=TEXT,
                font=FONT_UI,
                anchor="w",
            ).grid(row=row, column=0, sticky="w", padx=(14, 10), pady=(4, 8))
            tk.Label(
                table,
                text=spec.button.upper(),
                bg=PANEL_BG,
                fg=TEXT_DIM,
                font=FONT_MONO,
                anchor="w",
            ).grid(row=row, column=1, sticky="w", padx=(0, 10), pady=(4, 8))
            confirm = tk.BooleanVar(value=spec.confirm)
            self._spell_confirm_vars[spec.name] = confirm
            self._check_button(table, "", confirm, self._on_spell_setting_changed).grid(
                row=row, column=5, sticky="w", pady=(4, 8)
            )
            enabled = tk.BooleanVar(value=spec.enabled)
            self._spell_enabled_vars[spec.name] = enabled
            self._check_button(table, "", enabled, self._on_spell_setting_changed).grid(
                row=row, column=2, sticky="w", pady=(4, 8)
            )
            cooldown = tk.StringVar(value=f"{spec.cooldown:.1f}")
            self._spell_cooldown_vars[spec.name] = cooldown
            self._seconds_spinbox(
                table, cooldown, maximum=300.0, increment=0.5
            ).grid(row=row, column=3, sticky="w", padx=(0, 10), pady=(4, 8))
            cast_time = tk.StringVar(value=f"{spec.cast_time:.1f}")
            self._spell_cast_vars[spec.name] = cast_time
            self._seconds_spinbox(
                table, cast_time, maximum=10.0, increment=0.1
            ).grid(row=row, column=4, sticky="w", pady=(4, 8))

        ability_panel = RoundedFrame(
            page, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        ability_panel.pack(fill=tk.X, pady=(14, 0))
        tk.Label(
            ability_panel,
            text="DISMOUNT ABILITY",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_SECTION,
        ).pack(anchor="w", padx=14, pady=(10, 6))
        ability_body = tk.Frame(ability_panel, bg=PANEL_BG)
        ability_body.pack(fill=tk.X, padx=14, pady=(0, 12))
        self._check_button(
            ability_body,
            "Press LT when attacked at a node",
            self._dismount_ability_enabled,
            self._on_combat_setting_changed,
        ).pack(anchor="w", pady=(0, 8))
        ability_fields = tk.Frame(ability_body, bg=PANEL_BG)
        ability_fields.pack(fill=tk.X)
        for label, variable, maximum in (
            (
                "DISMOUNT COOLDOWN (S)",
                self._dismount_cooldown,
                DISMOUNT_COOLDOWN_MAX,
            ),
            ("ABILITY COOLDOWN (S)", self._ability_cooldown, ABILITY_COOLDOWN_MAX),
        ):
            column = tk.Frame(ability_fields, bg=PANEL_BG)
            column.pack(side=tk.LEFT, padx=(0, 20))
            tk.Label(
                column, text=label, bg=PANEL_BG, fg=TEXT_FAINT, font=FONT_SECTION
            ).pack(anchor="w")
            self._seconds_spinbox(
                column,
                variable,
                maximum=maximum,
                increment=0.5,
                command=self._on_combat_setting_changed,
            ).pack(anchor="w", pady=(4, 0))
        tk.Label(
            ability_body,
            text=(
                "Dismount cooldown waits from the dismount to the LT press. "
                "Ability cooldown keeps two presses apart; 0 means no limit."
            ),
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(8, 0))

        defense_panel = RoundedFrame(
            page, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        defense_panel.pack(fill=tk.X, pady=(14, 0))
        tk.Label(
            defense_panel,
            text="AUTO DEFENSE",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_SECTION,
        ).pack(anchor="w", padx=14, pady=(10, 6))
        defense_body = tk.Frame(defense_panel, bg=PANEL_BG)
        defense_body.pack(fill=tk.X, padx=14, pady=(0, 12))
        self._check_button(
            defense_body,
            "Auto defense",
            self._auto_defense_enabled,
            self._on_combat_setting_changed,
        ).pack(anchor="w", pady=(0, 8))
        defense_fields = tk.Frame(defense_body, bg=PANEL_BG)
        defense_fields.pack(fill=tk.X)
        retreat_column = tk.Frame(defense_fields, bg=PANEL_BG)
        retreat_column.pack(side=tk.LEFT, padx=(0, 20))
        tk.Label(
            retreat_column,
            text="RETREAT HEALTH (%)",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_SECTION,
        ).pack(anchor="w")
        self._percent_spinbox(
            retreat_column,
            self._retreat_health_percent,
            maximum=RETREAT_HEALTH_PERCENT_MAX,
            increment=5,
            command=self._on_combat_setting_changed,
        ).pack(anchor="w", pady=(4, 0))
        for label, variable, values in (
            ("POTION BUTTON", self._heal_potion_button, defense_rules.POTION_BUTTON_CHOICES),
            ("INTERRUPT SPELL", self._interrupt_spell, defense_rules.INTERRUPT_SPELL_CHOICES),
        ):
            column = tk.Frame(defense_fields, bg=PANEL_BG)
            column.pack(side=tk.LEFT, padx=(0, 20))
            tk.Label(
                column, text=label, bg=PANEL_BG, fg=TEXT_FAINT, font=FONT_SECTION
            ).pack(anchor="w")
            box = RoundedField(column, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
            box.pack(anchor="w", pady=(4, 0))
            combo = ttk.Combobox(
                box.body,
                textvariable=variable,
                values=values,
                state="readonly",
                style="Dark.TCombobox",
                font=FONT_UI,
                width=12,
            )
            combo.pack(fill=tk.BOTH, expand=True)
            combo.bind("<<ComboboxSelected>>", self._on_combat_setting_changed)
        tk.Label(
            defense_body,
            text=(
                "Stops the harvest and route when attacked, fights the attacker "
                "or retreats below the health percent, then returns to the node. "
                "The interrupt spell is used against a dangerous enemy cast. "
                "A potion is used below 45% health when a potion button is set."
            ),
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(8, 0))

        preset_panel = RoundedFrame(
            page, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        preset_panel.pack(fill=tk.X, pady=(14, 0))
        tk.Label(
            preset_panel,
            text="PRESETS",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_SECTION,
        ).pack(anchor="w", padx=14, pady=(10, 6))
        preset_body = tk.Frame(preset_panel, bg=PANEL_BG)
        preset_body.pack(fill=tk.X, padx=14, pady=(0, 12))
        preset_secondary = dict(
            bg=FIELD_BG, fg=TEXT, border=BORDER, hover_bg=FIELD_HOVER, hover_fg=ACCENT_BRIGHT
        )

        preset_name_row = tk.Frame(preset_body, bg=PANEL_BG)
        preset_name_row.pack(fill=tk.X)
        preset_name_field = RoundedField(
            preset_name_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        preset_name_field.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Entry(
            preset_name_field.body,
            textvariable=self._preset_name,
            bg=FIELD_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_UI,
        ).pack(fill=tk.BOTH, expand=True)
        HoverButton(
            preset_name_row,
            text="Save preset",
            command=self._save_preset,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
            **preset_secondary,
        ).pack(side=tk.LEFT, padx=(8, 0))

        preset_list_row = tk.Frame(preset_body, bg=PANEL_BG)
        preset_list_row.pack(fill=tk.X, pady=(8, 0))
        preset_list_field = RoundedField(
            preset_list_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        preset_list_field.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._preset_combo = ttk.Combobox(
            preset_list_field.body,
            textvariable=self._preset_choice,
            values=self._preset_names(),
            state="readonly",
            style="Dark.TCombobox",
            font=FONT_UI,
        )
        self._preset_combo.pack(fill=tk.BOTH, expand=True)
        for text, command in (("Load", self._load_preset), ("Delete", self._delete_preset)):
            HoverButton(
                preset_list_row,
                text=text,
                command=command,
                font=FONT_TINY,
                padx=12,
                pady=5,
                radius=RADIUS_SM,
                **preset_secondary,
            ).pack(side=tk.LEFT, padx=(8, 0))
        tk.Label(
            preset_body,
            text="A preset stores the spell timers and their ON and CONFIRM boxes.",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(8, 0))

        tk.Label(
            page,
            text="X, Y and B are the main-hand spell slots in the Albion controller layout.",
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(anchor="w", pady=(10, 0))
        tk.Label(
            page,
            text="Tick CONFIRM when the game needs a second button press to cast the spell.",
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(anchor="w", pady=(3, 0))

    def _build_settings_tab(self, parent: tk.Misc) -> None:
        """Build the SETTINGS tab: the settings that are not used while playing."""
        page = tk.Frame(parent, bg=BG)
        page.pack(fill=tk.BOTH, expand=True, padx=22, pady=(16, 18))

        head = tk.Frame(page, bg=BG)
        head.pack(fill=tk.X)
        tk.Label(
            head, text="Settings", bg=BG, fg=TEXT, font=("Segoe UI Semibold", 16)
        ).pack(anchor="w")
        tk.Label(
            head,
            text=(
                "Node tiers, the radar filter, the legend, the sound and the log. "
                "These can wait until you stop playing."
            ),
            bg=BG,
            fg=TEXT_FAINT,
            font=FONT_SUB,
        ).pack(anchor="w", pady=(3, 0))

        # The cards are taller than the window, so this tab scrolls.
        scroll_area = tk.Frame(page, bg=BG)
        scroll_area.pack(fill=tk.BOTH, expand=True, pady=(14, 0))
        scrollbar = ttk.Scrollbar(
            scroll_area, orient="vertical", style="Dark.Vertical.TScrollbar"
        )
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas = tk.Canvas(
            scroll_area,
            bg=BG,
            highlightthickness=0,
            bd=0,
            yscrollcommand=scrollbar.set,
        )
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.configure(command=canvas.yview)
        self._settings_canvas = canvas

        holder = tk.Frame(canvas, bg=BG)
        self._settings_window = canvas.create_window((0, 0), window=holder, anchor="nw")
        holder.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(self._settings_window, width=event.width),
        )

        inner = tk.Frame(holder, bg=BG)
        inner.pack(fill=tk.BOTH, expand=True, padx=(0, 12), pady=(0, 12))

        resources = self._rail_section(inner, "RESOURCE FILTER")
        order_row = tk.Frame(resources, bg=str(resources.cget("bg")))
        order_row.pack(fill=tk.X)
        tk.Label(
            order_row,
            text="Node priority",
            bg=str(order_row.cget("bg")),
            fg=TEXT_DIM,
            font=FONT_TINY,
        ).pack(side=tk.LEFT)
        order_field = RoundedField(
            order_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        order_field.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(10, 0))
        order_entry = tk.Entry(
            order_field.body,
            textvariable=self._node_order_var,
            bg=FIELD_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_UI,
        )
        order_entry.pack(fill=tk.BOTH, expand=True)
        order_entry.bind("<FocusOut>", self._on_node_order_changed)
        order_entry.bind("<Return>", self._on_node_order_changed)
        tk.Label(
            resources,
            text="empty = nearest",
            bg=str(resources.cget("bg")),
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(anchor="w", pady=(3, 0))

        padding_row = tk.Frame(resources, bg=str(resources.cget("bg")))
        padding_row.pack(fill=tk.X, pady=(9, 0))
        tk.Label(
            padding_row,
            text="Heightmap pad",
            bg=str(padding_row.cget("bg")),
            fg=TEXT_DIM,
            font=FONT_TINY,
        ).pack(side=tk.LEFT)
        padding_field = RoundedField(
            padding_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        padding_field.pack(side=tk.RIGHT)
        padding_spinbox = tk.Spinbox(
            padding_field.body,
            textvariable=self._height_padding,
            from_=0,
            to=MAX_HEIGHT_PADDING,
            increment=1,
            width=4,
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=self._on_height_padding_changed,
        )
        padding_spinbox.pack(fill=tk.BOTH, expand=True)
        padding_spinbox.bind("<FocusOut>", self._on_height_padding_changed)
        padding_spinbox.bind("<Return>", self._on_height_padding_changed)
        tk.Label(
            padding_row,
            text="cells",
            bg=str(padding_row.cget("bg")),
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(side=tk.RIGHT, padx=(0, 6))

        amount_row = tk.Frame(resources, bg=str(resources.cget("bg")))
        amount_row.pack(fill=tk.X, pady=(9, 0))
        tk.Label(
            amount_row,
            text="Skip nodes with 4 charges or less",
            bg=str(amount_row.cget("bg")),
            fg=TEXT_DIM,
            font=FONT_TINY,
        ).pack(side=tk.LEFT)
        amount_field = RoundedField(
            amount_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        amount_field.pack(side=tk.RIGHT)
        amount_spinbox = tk.Spinbox(
            amount_field.body,
            textvariable=self._min_node_amount,
            from_=MIN_NODE_AMOUNT_MIN,
            to=MIN_NODE_AMOUNT_MAX,
            increment=1,
            width=4,
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=self._on_min_node_amount_changed,
        )
        amount_spinbox.pack(fill=tk.BOTH, expand=True)
        amount_spinbox.bind("<FocusOut>", self._on_min_node_amount_changed)
        amount_spinbox.bind("<Return>", self._on_min_node_amount_changed)
        auto_move = self._rail_section(inner, "AUTO MOVE")
        auto_move_bg = str(auto_move.cget("bg"))
        self._check_button(
            auto_move,
            "Require mount to walk",
            self._require_mount_to_walk,
            self._on_mount_walk_setting_changed,
        ).pack(anchor="w")
        tk.Label(
            auto_move,
            text="When on, the character mounts first and never walks on foot.",
            bg=auto_move_bg,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(4, 0))
        self._check_button(
            auto_move,
            "Avoid mobs",
            self._avoid_mobs,
            self._on_avoid_mobs_changed,
        ).pack(anchor="w", pady=(10, 0))
        tk.Label(
            auto_move,
            text="When on, the route goes around mobs on the map when a way past exists.",
            bg=auto_move_bg,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(4, 0))

        legend = self._rail_section(inner, "LEGEND")
        for index, (label, color, shape) in enumerate(
            (
                ("You", ACCENT, "dot"),
                ("Players", COLOR_PLAYER, "circle"),
                ("Mobs", COLOR_MOB, "circle"),
                ("Resources", COLOR_RESOURCE, "square"),
                ("Chests", COLOR_CHEST, "diamond"),
                ("Objects", COLOR_OBJECT, "triangle"),
            )
        ):
            cell = tk.Frame(legend, bg=str(legend.cget("bg")))
            cell.grid(row=index % 3, column=index // 3, sticky="w", padx=(0, 12), pady=2)
            self._legend_marker(cell, color, shape)
            tk.Label(
                cell, text=label, bg=str(cell.cget("bg")), fg=TEXT_DIM, font=FONT_TINY
            ).pack(side=tk.LEFT)

        alerts = self._rail_section(inner, "ALERTS")
        alerts_bg = str(alerts.cget("bg"))
        self._check_button(
            alerts,
            "Player alert",
            self._player_alert_enabled,
            self._on_alert_setting_changed,
        ).pack(anchor="w")
        self._check_button(
            alerts,
            "Rare node alert",
            self._rare_alert_enabled,
            self._on_alert_setting_changed,
        ).pack(anchor="w")
        alert_row = tk.Frame(alerts, bg=alerts_bg)
        alert_row.pack(fill=tk.X, pady=(9, 0))
        tk.Label(
            alert_row, text="Range", bg=alerts_bg, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT)
        alert_field = RoundedField(alert_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        alert_field.pack(side=tk.RIGHT)
        alert_spinbox = tk.Spinbox(
            alert_field.body,
            textvariable=self._player_alert_range,
            from_=PLAYER_ALERT_RANGE_MIN,
            to=PLAYER_ALERT_RANGE_MAX,
            increment=10,
            width=5,
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=self._on_alert_setting_changed,
        )
        alert_spinbox.pack(fill=tk.BOTH, expand=True)
        alert_spinbox.bind("<FocusOut>", self._on_alert_setting_changed)
        alert_spinbox.bind("<Return>", self._on_alert_setting_changed)
        tk.Label(
            alert_row, text="units", bg=alerts_bg, fg=TEXT_FAINT, font=FONT_TINY
        ).pack(side=tk.RIGHT, padx=(0, 6))

        sound = self._rail_section(inner, "SOUND")
        sound_bg = str(sound.cget("bg"))
        sound_field = RoundedField(sound, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        sound_field.pack(fill=tk.X)
        sound_combo = ttk.Combobox(
            sound_field.body,
            textvariable=self._sound_var,
            values=[SOUND_LABELS[name] for name in SOUND_CHOICES],
            state="readonly",
            style="Dark.TCombobox",
            font=FONT_UI,
        )
        sound_combo.pack(fill=tk.BOTH, expand=True)
        sound_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_sound_setting_changed())
        sound_combo.bind(
            "<FocusIn>", lambda _e: sound_field.configure(highlightbackground=ACCENT)
        )
        sound_combo.bind(
            "<FocusOut>", lambda _e: sound_field.configure(highlightbackground=BORDER)
        )
        volume_row = tk.Frame(sound, bg=sound_bg)
        volume_row.pack(fill=tk.X, pady=(10, 0))
        tk.Label(
            volume_row, text="Volume", bg=sound_bg, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT)
        ValueSlider(
            volume_row,
            variable=self._sound_volume,
            minimum=float(MIN_VOLUME),
            maximum=float(MAX_VOLUME),
            command=self._on_sound_setting_changed,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(12, 8))
        self._sound_volume_label = tk.Label(
            volume_row,
            text=_volume_percent_text(self._sound_volume.get()),
            width=5,
            anchor="e",
            bg=sound_bg,
            fg=TEXT_DIM,
            font=FONT_TINY,
        )
        self._sound_volume_label.pack(side=tk.LEFT)
        self._sound_volume.trace_add("write", self._on_sound_volume_changed)
        sound_controls = tk.Frame(sound, bg=sound_bg)
        sound_controls.pack(fill=tk.X, pady=(9, 0))
        self._check_button(
            sound_controls,
            "Mute",
            self._sound_muted,
            self._on_sound_setting_changed,
        ).pack(side=tk.LEFT)
        HoverButton(
            sound_controls,
            text="Test sound",
            command=self._test_sound,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT)

        logs = self._rail_section(inner, "LOG")
        logs_bg = str(logs.cget("bg"))
        self._check_button(
            logs,
            "Debug log file",
            self._debug_log_enabled,
            self._on_log_setting_changed,
        ).pack(anchor="w")
        tk.Label(
            logs,
            text="One line per action in ~/.ass_radar/logs.",
            bg=logs_bg,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(4, 0))
        self._check_button(
            logs,
            "Market watch",
            self._market_watch_enabled,
            self._on_market_watch_changed,
        ).pack(anchor="w", pady=(8, 0))
        tk.Label(
            logs,
            text="Records events that may carry market prices. Debug only.",
            bg=logs_bg,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(4, 0))
        panel_card = self._rail_section(inner, "PHONE PANEL")
        panel_bg = str(panel_card.cget("bg"))
        self._check_button(
            panel_card,
            "Phone panel",
            self._phone_panel_on,
            self._on_phone_panel_changed,
        ).pack(anchor="w")
        tk.Label(
            panel_card,
            textvariable=self._panel_url,
            bg=panel_bg,
            fg=ACCENT_BRIGHT,
            font=FONT_MONO,
            anchor="w",
            justify=tk.LEFT,
            wraplength=760,
        ).pack(anchor="w", pady=(6, 0))
        tk.Label(
            panel_card,
            text="Open this address on the phone. Both must use the same wifi.",
            bg=panel_bg,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(3, 0))
        pin_row = tk.Frame(panel_card, bg=panel_bg)
        pin_row.pack(fill=tk.X, pady=(9, 0))
        tk.Label(
            pin_row, text="PIN", bg=panel_bg, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT)
        pin_field = RoundedField(pin_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        pin_field.pack(side=tk.RIGHT)
        pin_entry = tk.Entry(
            pin_field.body,
            textvariable=self._phone_panel_pin,
            width=6,
            justify="center",
            show="\u2022",
            bg=FIELD_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_MONO,
        )
        pin_entry.pack(fill=tk.BOTH, expand=True)
        pin_entry.bind("<FocusOut>", self._on_panel_pin_changed)
        pin_entry.bind("<Return>", self._on_panel_pin_changed)
        tk.Label(
            panel_card,
            text="4 digits. The page asks for it once and keeps a cookie.",
            bg=panel_bg,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=760,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(4, 0))
        self._bind_settings_wheel(canvas)

    def _build_market_card(self, parent: tk.Misc) -> None:
        """Build the MARKET card at the bottom of the tab, closed by default."""
        card = RoundedFrame(
            parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        card.pack(side=tk.TOP, fill=tk.X, pady=(0, 10))
        header = tk.Frame(card, bg=PANEL_BG, cursor="hand2")
        header.pack(side=tk.TOP, fill=tk.X, padx=12, pady=(9, 6))
        chevron = tk.Label(
            header,
            text=RAIL_CLOSED_MARK,
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            cursor="hand2",
        )
        chevron.pack(side=tk.LEFT)
        title = tk.Label(
            header,
            text="MARKET",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_SECTION,
            cursor="hand2",
        )
        title.pack(side=tk.LEFT, padx=(5, 0))
        dump_label = tk.Label(
            header,
            text=f"dump: {MARKET_WATCH.dump_path}",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            cursor="hand2",
        )
        dump_label.pack(side=tk.RIGHT, padx=(8, 0))
        for widget in (header, chevron, title, dump_label):
            widget.bind("<Button-1>", lambda _event: self._toggle_market_card())
        body = tk.Frame(card, bg=PANEL_BG)
        summary_field = RoundedField(
            body, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        summary_field.pack(fill=tk.X, padx=12, pady=(0, 6))
        summary_row = tk.Frame(summary_field.body, bg=FIELD_BG)
        summary_row.pack(fill=tk.BOTH, expand=True)
        summary_text = tk.Text(
            summary_row,
            height=6,
            wrap=tk.NONE,
            bg=FIELD_BG,
            fg=TEXT_DIM,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_MONO,
            state=tk.DISABLED,
        )
        summary_scroll = ttk.Scrollbar(
            summary_row,
            orient="vertical",
            style="Dark.Vertical.TScrollbar",
            command=summary_text.yview,
        )
        summary_text.configure(yscrollcommand=summary_scroll.set)
        summary_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        summary_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        offers_field = RoundedField(
            body, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        offers_field.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 6))
        offers_row = tk.Frame(offers_field.body, bg=FIELD_BG)
        offers_row.pack(fill=tk.BOTH, expand=True)
        offers_text = tk.Text(
            offers_row,
            height=8,
            wrap=tk.NONE,
            bg=FIELD_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_MONO,
            state=tk.DISABLED,
        )
        offers_scroll = ttk.Scrollbar(
            offers_row,
            orient="vertical",
            style="Dark.Vertical.TScrollbar",
            command=offers_text.yview,
        )
        offers_text.configure(yscrollcommand=offers_scroll.set)
        offers_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        offers_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        field = RoundedField(body, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        field.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))
        row = tk.Frame(field.body, bg=FIELD_BG)
        row.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(
            row,
            height=10,
            wrap=tk.NONE,
            bg=FIELD_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_MONO,
            state=tk.DISABLED,
        )
        scrollbar = ttk.Scrollbar(
            row, orient="vertical", style="Dark.Vertical.TScrollbar", command=text.yview
        )
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        actions = tk.Frame(body, bg=PANEL_BG)
        actions.pack(fill=tk.X, padx=12, pady=(0, 10))
        tk.Label(
            actions,
            text="Newest line at the bottom. Read-only.",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(side=tk.LEFT)
        HoverButton(
            actions,
            text="Clear",
            command=self._clear_market_lines,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT)
        HoverButton(
            actions,
            text="Save market dump",
            command=self._save_market_dump,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
            font=FONT_TINY,
            padx=12,
            pady=5,
            radius=RADIUS_SM,
        ).pack(side=tk.RIGHT, padx=(0, 8))
        self._market_card_body = body
        self._market_card_chevron = chevron
        self._market_text = text
        self._market_summary_text = summary_text
        self._market_offers_text = offers_text

    def _toggle_market_card(self) -> None:
        """Open or close the MARKET card without moving any other card."""
        self._market_card_open = not self._market_card_open
        body = self._market_card_body
        if body is not None:
            if self._market_card_open:
                body.pack(side=tk.TOP, fill=tk.X)
            else:
                body.pack_forget()
        chevron = self._market_card_chevron
        if chevron is not None:
            chevron.configure(
                text=RAIL_OPEN_MARK if self._market_card_open else RAIL_CLOSED_MARK
            )
        if self._market_card_open:
            self._market_lines_shown = ()
            self._market_summary_shown = ()
            self._market_offers_shown = ()
            self._render_market_lines()

    def _on_market_watch_changed(self) -> None:
        """Turn the shared market watch on or off and save the switch."""
        self._sync_market_watch()
        self._schedule_settings_save()

    def _sync_market_watch(self) -> None:
        """Match the shared watch to the switch, and run the MARKET tab."""
        self._sync_market_tab()

    def _cancel_market_tick(self) -> None:
        """Stop the market redraw timer."""
        pending = getattr(self, "_market_tick_after", None)
        if pending is None:
            return
        try:
            self._root.after_cancel(pending)
        except (AttributeError, tk.TclError):
            pass
        self._market_tick_after = None

    def _market_watch_tick(self) -> None:
        """Refresh the MARKET tab log while the watch is on."""
        self._market_tab_tick()

    def _render_market_lines(self) -> None:
        """Show the code summary and the newest lines in the MARKET card."""
        text = getattr(self, "_market_text", None)
        if text is None or not getattr(self, "_market_card_open", False):
            return
        summary = tuple(MARKET_WATCH.summary_lines())
        if summary != getattr(self, "_market_summary_shown", ()):
            self._market_summary_shown = summary
            self._write_market_text(
                getattr(self, "_market_summary_text", None), "\n".join(summary)
            )
        offers = tuple(
            format_offer_row(offer) for offer in MARKET_FEED.offers()[-200:]
        )
        if offers != getattr(self, "_market_offers_shown", ()):
            self._market_offers_shown = offers
            offers_body = "\n".join(offers) if offers else "No offers yet."
            self._write_market_text(
                getattr(self, "_market_offers_text", None), offers_body, scroll=True
            )
        lines = tuple(MARKET_WATCH.lines())
        if lines == self._market_lines_shown:
            return
        self._market_lines_shown = lines
        body = "\n".join(lines) if lines else "No market lines yet."
        self._write_market_text(text, body, scroll=True)

    def _write_market_text(
        self, widget: tk.Text | None, body: str, *, scroll: bool = False
    ) -> None:
        """Replace the text of one read-only market area."""
        if widget is None:
            return
        try:
            widget.configure(state=tk.NORMAL)
            widget.delete("1.0", tk.END)
            widget.insert(tk.END, body)
            if scroll:
                widget.see(tk.END)
            widget.configure(state=tk.DISABLED)
        except tk.TclError:
            return

    def _clear_market_lines(self) -> None:
        """Empty the market watch buffer, the offers and the card."""
        MARKET_WATCH.clear()
        MARKET_FEED.clear()
        self._market_lines_shown = ()
        self._market_summary_shown = ()
        self._market_offers_shown = ()
        self._flips_shown = ()
        self._render_market_lines()
        self._render_flips()

    def _save_market_dump(self) -> None:
        """Write the detail lines to a timestamped file and show the path."""
        path = MARKET_WATCH.save_dump()
        if path is None:
            self.set_status("Could not save the market dump")
            return
        self.set_status(f"Market dump saved: {path}")

    def _build_flips_card(self, parent: tk.Misc) -> None:
        """Build the FLIPS card at the bottom of the tab, closed by default."""
        card = RoundedFrame(
            parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        card.pack(side=tk.TOP, fill=tk.X, pady=(0, 10))
        header = tk.Frame(card, bg=PANEL_BG, cursor="hand2")
        header.pack(side=tk.TOP, fill=tk.X, padx=12, pady=(9, 6))
        chevron = tk.Label(
            header,
            text=RAIL_CLOSED_MARK,
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            cursor="hand2",
        )
        chevron.pack(side=tk.LEFT)
        title = tk.Label(
            header,
            text="FLIPS",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_SECTION,
            cursor="hand2",
        )
        title.pack(side=tk.LEFT, padx=(5, 0))
        for widget in (header, chevron, title):
            widget.bind("<Button-1>", lambda _event: self._toggle_flips_card())
        body = tk.Frame(card, bg=PANEL_BG)
        field = RoundedField(body, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        field.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))
        row = tk.Frame(field.body, bg=FIELD_BG)
        row.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(
            row,
            height=10,
            wrap=tk.NONE,
            bg=FIELD_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            font=FONT_MONO,
            state=tk.DISABLED,
        )
        scrollbar = ttk.Scrollbar(
            row, orient="vertical", style="Dark.Vertical.TScrollbar", command=text.yview
        )
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tax_row = tk.Frame(body, bg=PANEL_BG)
        tax_row.pack(fill=tk.X, padx=12, pady=(0, 6))
        tk.Label(
            tax_row, text="Market tax", bg=PANEL_BG, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT)
        tax_field = RoundedField(tax_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        tax_field.pack(side=tk.RIGHT)
        tax_spinbox = tk.Spinbox(
            tax_field.body,
            textvariable=self._market_tax,
            from_=MARKET_TAX_MIN,
            to=MARKET_TAX_MAX,
            increment=1,
            width=5,
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=self._on_flip_setting_changed,
        )
        tax_spinbox.pack(fill=tk.BOTH, expand=True)
        tax_spinbox.bind("<FocusOut>", self._on_flip_setting_changed)
        tax_spinbox.bind("<Return>", self._on_flip_setting_changed)
        profit_row = tk.Frame(body, bg=PANEL_BG)
        profit_row.pack(fill=tk.X, padx=12, pady=(0, 6))
        tk.Label(
            profit_row, text="Min profit", bg=PANEL_BG, fg=TEXT_DIM, font=FONT_TINY
        ).pack(side=tk.LEFT)
        profit_field = RoundedField(
            profit_row, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD
        )
        profit_field.pack(side=tk.RIGHT)
        profit_spinbox = tk.Spinbox(
            profit_field.body,
            textvariable=self._market_min_profit,
            from_=0,
            to=MARKET_MIN_PROFIT_MAX,
            increment=MARKET_MIN_PROFIT_STEP,
            width=10,
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=self._on_flip_setting_changed,
        )
        profit_spinbox.pack(fill=tk.BOTH, expand=True)
        profit_spinbox.bind("<FocusOut>", self._on_flip_setting_changed)
        profit_spinbox.bind("<Return>", self._on_flip_setting_changed)
        premium_row = tk.Frame(body, bg=PANEL_BG)
        premium_row.pack(fill=tk.X, padx=12, pady=(0, 10))
        self._check_button(
            premium_row,
            "Premium",
            self._market_premium,
            self._on_market_premium_changed,
        ).pack(side=tk.LEFT)
        tk.Label(
            premium_row,
            text="4% sales tax instead of 8%",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
        ).pack(side=tk.LEFT, padx=(8, 0))
        self._flips_card_body = body
        self._flips_card_chevron = chevron
        self._flips_text = text

    def _toggle_flips_card(self) -> None:
        """Open or close the FLIPS card without moving any other card."""
        self._flips_card_open = not self._flips_card_open
        body = self._flips_card_body
        if body is not None:
            if self._flips_card_open:
                body.pack(side=tk.TOP, fill=tk.X)
            else:
                body.pack_forget()
        chevron = self._flips_card_chevron
        if chevron is not None:
            chevron.configure(
                text=RAIL_OPEN_MARK if self._flips_card_open else RAIL_CLOSED_MARK
            )
        if self._flips_card_open:
            self._flips_shown = ()
            self._render_flips()

    def _on_flip_setting_changed(self, _event: Any = None) -> None:
        """Clamp the flip controls, redraw the rows and save the settings."""
        self._market_tax.set(self._market_tax_value())
        self._market_min_profit.set(self._market_min_profit_value())
        self._render_flips()
        self._schedule_settings_save()

    def _on_market_premium_changed(self) -> None:
        """Set the sales tax to 4% with Premium, and 8% without it."""
        if self._market_premium.get():
            self._market_tax.set(MARKET_PREMIUM_TAX)
        else:
            self._market_tax.set(MARKET_TAX_DEFAULT)
        self._on_market_filter_changed()

    def _market_tax_value(self) -> int:
        """Return the sales tax percent, 4 to 8."""
        try:
            value = int(self._market_tax.get())
        except (tk.TclError, ValueError):
            return MARKET_TAX_DEFAULT
        return max(MARKET_TAX_MIN, min(MARKET_TAX_MAX, value))

    def _market_min_profit_value(self) -> int:
        """Return the smallest total profit to show."""
        try:
            value = int(self._market_min_profit.get())
        except (tk.TclError, ValueError):
            return MARKET_MIN_PROFIT_MIN
        return max(MARKET_MIN_PROFIT_MIN, min(MARKET_MIN_PROFIT_MAX, value))

    def _render_flips(self) -> None:
        """Show the flips, highest total profit first, in the FLIPS card."""
        text = getattr(self, "_flips_text", None)
        if text is None or not getattr(self, "_flips_card_open", False):
            return
        try:
            market_flip_list = flips(
                MARKET_FEED.offers(),
                self._market_tax_value() / 100.0,
                float(self._market_min_profit_value()),
                now_ms=int(time.time() * 1000),
                setup_fee=bool(self._market_setup_fee.get()),
                max_age_minutes=self._market_max_age_value(),
            )
        except Exception:
            market_flip_list = []
        rows = tuple(
            format_flip_row(item) for item in market_flip_list[:MAX_FLIP_ROWS]
        )
        if rows == getattr(self, "_flips_shown", ()):
            return
        self._flips_shown = rows
        body = "\n".join(rows) if rows else "No flips yet."
        self._write_market_text(text, body)

    def _bind_settings_wheel(self, widget: tk.Misc) -> None:
        """Send the wheel to the SETTINGS tab scroll while the pointer is over it."""
        widget.bind("<MouseWheel>", self._on_settings_wheel)
        for child in widget.winfo_children():
            self._bind_settings_wheel(child)

    def _on_settings_wheel(self, event: tk.Event[Any]) -> str:
        """Scroll the SETTINGS tab and stop the wheel from changing a spinbox."""
        self._settings_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _seconds_spinbox(
        self,
        parent: tk.Misc,
        variable: tk.StringVar,
        *,
        maximum: float,
        increment: float,
        command: Callable[[Any], None] | None = None,
    ) -> tk.Frame:
        """Return a rounded spinbox field for a timer value in seconds."""
        handler = command or self._on_spell_setting_changed
        field = RoundedField(parent, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        spinbox = tk.Spinbox(
            field.body,
            textvariable=variable,
            from_=0.0,
            to=maximum,
            increment=increment,
            width=7,
            format="%.1f",
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=handler,
        )
        spinbox.pack(fill=tk.BOTH, expand=True)
        spinbox.bind("<FocusOut>", handler)
        spinbox.bind("<Return>", handler)
        return field

    def _percent_spinbox(
        self,
        parent: tk.Misc,
        variable: tk.StringVar,
        *,
        maximum: int,
        increment: int,
        command: Callable[[Any], None] | None = None,
    ) -> tk.Frame:
        """Return a rounded spinbox field for a whole percent value."""
        handler = command or self._on_combat_setting_changed
        field = RoundedField(parent, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        spinbox = tk.Spinbox(
            field.body,
            textvariable=variable,
            from_=RETREAT_HEALTH_PERCENT_MIN,
            to=maximum,
            increment=increment,
            width=7,
            format="%.0f",
            justify="right",
            font=FONT_MONO,
            bg=FIELD_BG,
            fg=TEXT,
            buttonbackground=FIELD_BG,
            insertbackground=TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            highlightbackground=FIELD_BG,
            highlightcolor=FIELD_BG,
            activebackground=FIELD_HOVER,
            command=handler,
        )
        spinbox.pack(fill=tk.BOTH, expand=True)
        spinbox.bind("<FocusOut>", handler)
        spinbox.bind("<Return>", handler)
        return field

    def _preset_names(self) -> list[str]:
        """Return the saved preset names in sorted order."""
        return sorted(getattr(self, "_presets", {}))

    def _refresh_preset_list(self) -> None:
        """Show the current preset names in the list."""
        names = self._preset_names()
        combo = getattr(self, "_preset_combo", None)
        if combo is not None:
            try:
                combo.configure(values=names)
            except tk.TclError:
                return
        if self._preset_choice.get() not in names:
            self._preset_choice.set("")

    def _save_preset(self) -> None:
        """Save the current spell settings under a name."""
        name = _preset_name(self._preset_name.get())
        if not name:
            self.set_status("Preset not saved: type a name first")
            return
        if len(name) > PRESET_NAME_MAX_LENGTH:
            self.set_status(
                f"Preset not saved: keep the name to {PRESET_NAME_MAX_LENGTH} characters"
            )
            return
        if name not in self._presets and len(self._presets) >= MAX_PRESETS:
            self.set_status(f"Preset not saved: the limit is {MAX_PRESETS} presets")
            return
        self._read_spell_fields()
        self._presets[name] = {
            spec.name: {
                "enabled": spec.enabled,
                "cooldown": spec.cooldown,
                "cast_time": spec.cast_time,
                "confirm": spec.confirm,
            }
            for spec in self._spells
        }
        self._refresh_preset_list()
        self._preset_choice.set(name)
        self._schedule_settings_save()
        self.set_status(f"Preset saved: {name}")

    def _load_preset(self) -> None:
        """Apply the spell settings of the chosen preset."""
        name = self._preset_choice.get().strip()
        preset = self._presets.get(name)
        if not name or preset is None:
            self.set_status("Preset not loaded: choose a preset first")
            return
        self._spells = self._spells_from_settings(preset)
        self._write_spell_fields()
        self._schedule_settings_save()
        self.set_status(f"Preset loaded: {name}")

    def _delete_preset(self) -> None:
        """Remove the saved copy of the chosen preset."""
        name = self._preset_choice.get().strip()
        if not name or name not in self._presets:
            self.set_status("Preset not deleted: choose a preset first")
            return
        del self._presets[name]
        self._refresh_preset_list()
        self._schedule_settings_save()
        self.set_status(f"Preset deleted: {name}")

    def _apply_settings(self) -> None:
        """Apply the saved selections to the new widgets."""
        data = self._settings
        for key, variable in (
            ("show_map_background", self._show_map_background),
            ("show_height_mask", self._show_height_mask),
            ("show_labels", self._show_labels),
            ("show_players", self._show_players),
            ("show_mobs", self._show_mobs),
            ("show_resources", self._show_resources),
            ("show_chests", self._show_chests),
            ("show_objects", self._show_objects),
            ("path_to_resource", self._path_to_resource),
            ("require_mount_to_walk", self._require_mount_to_walk),
            ("avoid_mobs", self._avoid_mobs),
            ("combat_casting", self._combat_casting_enabled),
            ("dismount_ability", self._dismount_ability_enabled),
            ("auto_defense", self._auto_defense_enabled),
            ("player_alert", self._player_alert_enabled),
            ("rare_alert", self._rare_alert_enabled),
            ("debug_log", self._debug_log_enabled),
            ("market_watch", self._market_watch_enabled),
        ):
            value = data.get(key)
            if isinstance(value, bool):
                variable.set(value)
        self._dismount_cooldown.set(
            f"{self._clamp_seconds(data.get('dismount_cooldown'), DISMOUNT_COOLDOWN_SECONDS, DISMOUNT_COOLDOWN_MAX):.1f}"
        )
        self._ability_cooldown.set(
            f"{self._clamp_seconds(data.get('ability_cooldown'), 0.0, ABILITY_COOLDOWN_MAX):.1f}"
        )
        self._retreat_health_percent.set(
            str(
                defense_rules.clamp_retreat_percent(
                    data.get("retreat_health_percent"),
                    RETREAT_HEALTH_PERCENT_DEFAULT,
                )
            )
        )
        self._heal_potion_button.set(
            defense_rules.normalize_potion_button(data.get("heal_potion_button"))
        )
        self._interrupt_spell.set(
            defense_rules.normalize_interrupt_spell(data.get("interrupt_spell"))
        )
        self._apply_sound_settings(data)
        alert_range = data.get("player_alert_range")
        if isinstance(alert_range, (int, float)) and not isinstance(alert_range, bool):
            if math.isfinite(float(alert_range)):
                self._player_alert_range.set(
                    max(
                        PLAYER_ALERT_RANGE_MIN,
                        min(PLAYER_ALERT_RANGE_MAX, float(alert_range)),
                    )
                )
        filter_value = data.get("resource_filter")
        if isinstance(filter_value, str):
            self._resource_filter.set(filter_value)
        self._apply_node_order_settings(data)
        self._prefer_higher_tier.set(prefer_higher_tier_from_settings(data))
        self._apply_min_node_amount_settings(data)
        tiers = data.get("tiers")
        if isinstance(tiers, dict):
            for name, values in tiers.items():
                if name not in self._tier_vars or not isinstance(values, list):
                    continue
                for tier in TIER_VALUES:
                    self._tier_vars[name][tier].set(tier in values)
        enchants = data.get("enchants")
        if isinstance(enchants, list):
            for value, variable in self._enchant_vars.items():
                variable.set(value in enchants)
        display_tiers = data.get("display_tiers")
        if isinstance(display_tiers, dict):
            for name, values in display_tiers.items():
                if name not in self._display_tier_vars or not isinstance(values, list):
                    continue
                for tier in TIER_VALUES:
                    self._display_tier_vars[name][tier].set(tier in values)
        display_enchants = data.get("display_enchants")
        if isinstance(display_enchants, list):
            for value, variable in self._display_enchant_vars.items():
                variable.set(value in display_enchants)
        zoom = data.get("zoom")
        if isinstance(zoom, (int, float)) and not isinstance(zoom, bool):
            self._zoom_var.set(max(0.1, min(6.0, float(zoom))))
        height_padding = data.get("height_padding")
        if isinstance(height_padding, int) and not isinstance(height_padding, bool):
            padding = max(0, min(MAX_HEIGHT_PADDING, height_padding))
            self._height_padding.set(padding)
            self._mask_padding = padding
        saved_spells = data.get("spells")
        if isinstance(saved_spells, dict):
            self._spells = self._spells_from_settings(saved_spells)
        self._presets = _presets_from_settings(data.get("presets"))
        self._apply_overlay_settings(data)
        self._apply_phone_panel_settings(data)
        tax = data.get("market_tax")
        if isinstance(tax, int) and not isinstance(tax, bool):
            self._market_tax.set(max(MARKET_TAX_MIN, min(MARKET_TAX_MAX, tax)))
        profit = data.get("market_min_profit")
        if isinstance(profit, int) and not isinstance(profit, bool):
            self._market_min_profit.set(
                max(MARKET_MIN_PROFIT_MIN, min(MARKET_MIN_PROFIT_MAX, profit))
            )
        else:
            self._market_min_profit.set(MARKET_MIN_PROFIT_MIN)
        premium = data.get("market_premium")
        if isinstance(premium, bool):
            self._market_premium.set(premium)
        self._apply_market_filters(data)
        self._rail_block_open = _rail_block_state(data)

    def _apply_phone_panel_settings(self, data: dict[str, Any]) -> None:
        """Load the phone panel switch and its 4 digit PIN."""
        enabled = data.get("phone_panel")
        if isinstance(enabled, bool):
            self._phone_panel_on.set(enabled)
        pin = normalize_panel_pin(data.get("panel_pin"))
        if pin:
            self._panel_pin = pin
            self._phone_panel_pin.set(pin)

    def _apply_overlay_settings(self, data: dict[str, Any]) -> None:
        """Load the overlay switch, size, opacity and place at start."""
        overlay_values = overlay_settings(data)
        self._overlay_settings = overlay_values
        self._overlay_enabled.set(overlay_values.enabled)
        self._overlay_size.set(OVERLAY_SIZE_LABELS[overlay_values.size])
        self._overlay_opacity.set(float(overlay_values.opacity))

    def _apply_sound_settings(self, data: dict[str, Any]) -> None:
        """Load the alert sound choice, the volume and the mute switch."""
        self._sound_var.set(SOUND_LABELS[normalize_sound(data.get("sound"))])
        self._sound_volume.set(float(clamp_volume(data.get("sound_volume"))))
        muted = data.get("sound_muted")
        if isinstance(muted, bool):
            self._sound_muted.set(muted)

    def _spells_from_settings(self, saved: dict[str, Any]) -> list[CastSpec]:
        """Rebuild the spell list from saved values, with safe fallbacks."""
        spells: list[CastSpec] = []
        for default in DEFAULT_ROTATION:
            entry = saved.get(default.name)
            if not isinstance(entry, dict):
                spells.append(default)
                continue
            enabled = entry.get("enabled")
            confirm = entry.get("confirm")
            spells.append(
                CastSpec(
                    default.name,
                    default.button,
                    self._clamp_seconds(
                        entry.get("cooldown"), default.cooldown, 300.0
                    ),
                    self._clamp_seconds(
                        entry.get("cast_time"), default.cast_time, 10.0
                    ),
                    enabled if isinstance(enabled, bool) else default.enabled,
                    default.modifier,
                    confirm if isinstance(confirm, bool) else default.confirm,
                )
            )
        return spells

    def _write_spell_fields(self) -> None:
        """Copy the spell list into the spinboxes and tick boxes."""
        if not hasattr(self, "_spell_cooldown_vars"):
            return
        for spec in self._spells:
            cooldown_var = self._spell_cooldown_vars.get(spec.name)
            cast_var = self._spell_cast_vars.get(spec.name)
            enabled_var = self._spell_enabled_vars.get(spec.name)
            confirm_var = self._spell_confirm_vars.get(spec.name)
            if (
                cooldown_var is None
                or cast_var is None
                or enabled_var is None
                or confirm_var is None
            ):
                continue
            cooldown_var.set(f"{spec.cooldown:.1f}")
            cast_var.set(f"{spec.cast_time:.1f}")
            enabled_var.set(spec.enabled)
            confirm_var.set(spec.confirm)

    def _read_spell_fields(self) -> None:
        """Copy the spinbox values into the spell list."""
        if not hasattr(self, "_spell_cooldown_vars"):
            return
        spells: list[CastSpec] = []
        for default in DEFAULT_ROTATION:
            cooldown_var = self._spell_cooldown_vars.get(default.name)
            cast_var = self._spell_cast_vars.get(default.name)
            enabled_var = self._spell_enabled_vars.get(default.name)
            confirm_var = self._spell_confirm_vars.get(default.name)
            if (
                cooldown_var is None
                or cast_var is None
                or enabled_var is None
                or confirm_var is None
            ):
                spells.append(default)
                continue
            cooldown = self._clamp_seconds(
                cooldown_var.get(), default.cooldown, 300.0
            )
            cast_time = self._clamp_seconds(
                cast_var.get(), default.cast_time, 10.0
            )
            cooldown_var.set(f"{cooldown:.1f}")
            cast_var.set(f"{cast_time:.1f}")
            spells.append(
                CastSpec(
                    default.name,
                    default.button,
                    cooldown,
                    cast_time,
                    bool(enabled_var.get()),
                    default.modifier,
                    bool(confirm_var.get()),
                )
            )
        self._spells = spells

    @staticmethod
    def _clamp_seconds(value: Any, fallback: float, maximum: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return fallback
        if not math.isfinite(number):
            return fallback
        return max(0.0, min(maximum, number))

    def _dismount_ability_on(self) -> bool:
        """Return the LT switch, or ``False`` when it is missing."""
        variable = getattr(self, "_dismount_ability_enabled", None)
        try:
            return bool(variable.get()) if variable is not None else False
        except tk.TclError:
            return False

    def _ability_seconds(self, name: str, fallback: float, maximum: float) -> float:
        """Return one dismount ability time, clamped to its range."""
        variable = getattr(self, name, None)
        try:
            value = float(variable.get()) if variable is not None else fallback
        except (AttributeError, TypeError, ValueError, tk.TclError):
            return fallback
        if not math.isfinite(value):
            return fallback
        return max(0.0, min(maximum, value))

    def _dismount_cooldown_value(self) -> float:
        """Return the wait from the dismount to the LT press."""
        return self._ability_seconds(
            "_dismount_cooldown", DISMOUNT_COOLDOWN_SECONDS, DISMOUNT_COOLDOWN_MAX
        )

    def _auto_defense_on(self) -> bool:
        """Return the auto defense switch, or ``False`` when it is missing."""
        variable = getattr(self, "_auto_defense_enabled", None)
        try:
            return bool(variable.get()) if variable is not None else False
        except tk.TclError:
            return False

    def _retreat_health_percent_value(self) -> int:
        """Return the retreat health percent as a whole number from 5 to 90."""
        variable = getattr(self, "_retreat_health_percent", None)
        try:
            value = variable.get() if variable is not None else RETREAT_HEALTH_PERCENT_DEFAULT
        except (AttributeError, tk.TclError):
            return RETREAT_HEALTH_PERCENT_DEFAULT
        return defense_rules.clamp_retreat_percent(
            value, RETREAT_HEALTH_PERCENT_DEFAULT
        )

    def _heal_potion_button_value(self) -> str:
        """Return the potion button name, or ``off`` when no heal is set."""
        variable = getattr(self, "_heal_potion_button", None)
        try:
            value = variable.get() if variable is not None else "off"
        except (AttributeError, tk.TclError):
            return "off"
        return defense_rules.normalize_potion_button(value)

    def _interrupt_spell_value(self) -> str:
        """Return the spell name used to interrupt a dangerous enemy cast."""
        variable = getattr(self, "_interrupt_spell", None)
        try:
            value = (
                variable.get()
                if variable is not None
                else defense_rules.DEFAULT_INTERRUPT_SPELL
            )
        except (AttributeError, tk.TclError):
            return defense_rules.DEFAULT_INTERRUPT_SPELL
        return defense_rules.normalize_interrupt_spell(value)

    def _ability_cooldown_value(self) -> float:
        """Return the shortest gap between two LT presses, 0 for no limit."""
        return self._ability_seconds("_ability_cooldown", 0.0, ABILITY_COOLDOWN_MAX)

    def _collect_settings(self) -> dict[str, Any]:
        """Return every saved selection as plain JSON-safe values."""
        self._read_spell_fields()
        return {
            "phone_panel": bool(self._phone_panel_on.get()),
            "panel_pin": self._panel_pin_value(),
            "show_map_background": bool(self._show_map_background.get()),
            "show_height_mask": bool(self._show_height_mask.get()),
            "show_labels": bool(self._show_labels.get()),
            "show_players": bool(self._show_players.get()),
            "show_mobs": bool(self._show_mobs.get()),
            "show_resources": bool(self._show_resources.get()),
            "show_chests": bool(self._show_chests.get()),
            "show_objects": bool(self._show_objects.get()),
            "path_to_resource": bool(self._path_to_resource.get()),
            "require_mount_to_walk": bool(self._require_mount_to_walk.get()),
            "avoid_mobs": bool(self._avoid_mobs.get()),
            "combat_casting": bool(self._combat_casting_enabled.get()),
            "dismount_ability": self._dismount_ability_on(),
            "dismount_cooldown": self._dismount_cooldown_value(),
            "ability_cooldown": self._ability_cooldown_value(),
            "auto_defense": self._auto_defense_on(),
            "retreat_health_percent": self._retreat_health_percent_value(),
            "heal_potion_button": self._heal_potion_button_value(),
            "interrupt_spell": self._interrupt_spell_value(),
            "player_alert": bool(self._player_alert_enabled.get()),
            "rare_alert": bool(self._rare_alert_enabled.get()),
            "debug_log": bool(self._debug_log_enabled.get()),
            "market_watch": bool(self._market_watch_enabled.get()),
            "market_tax": self._market_tax_value(),
            "market_min_profit": self._market_min_profit_value(),
            "market_premium": bool(self._market_premium.get()),
            **self._market_tab_settings(),
            "sound": self._selected_sound(),
            "sound_volume": self._sound_volume_value(),
            "sound_muted": bool(self._sound_muted.get()),
            "player_alert_range": self._alert_range_value(),
            "resource_filter": self._resource_filter.get(),
            NODE_ORDER_SETTING: self._node_order(),
            PREFER_HIGHER_TIER_SETTING: self._prefers_higher_tier(),
            MIN_NODE_AMOUNT_SETTING: self._min_node_amount_value(),
            "tiers": {
                name: [tier for tier, variable in tiers.items() if variable.get()]
                for name, tiers in self._tier_vars.items()
            },
            "enchants": [
                value for value, variable in self._enchant_vars.items() if variable.get()
            ],
            "display_tiers": {
                name: [tier for tier, variable in tiers.items() if variable.get()]
                for name, tiers in self._display_tier_vars.items()
            },
            "display_enchants": [
                value
                for value, variable in self._display_enchant_vars.items()
                if variable.get()
            ],
            "zoom": float(self._zoom_var.get()),
            "height_padding": self._height_padding_value(),
            "spells": {
                spec.name: {
                    "enabled": spec.enabled,
                    "cooldown": spec.cooldown,
                    "cast_time": spec.cast_time,
                    "confirm": spec.confirm,
                }
                for spec in self._spells
            },
            "presets": {
                name: {
                    spell: dict(values) for spell, values in preset.items()
                }
                for name, preset in self._presets.items()
            },
            "window": self._window_values(),
            "overlay": self._overlay_settings_dict(),
            "rail_blocks": dict(self._rail_block_open),
        }

    def _height_padding_value(self) -> int:
        """Return the heightmap padding as a whole number of grid cells."""
        try:
            value = int(self._height_padding.get())
        except (tk.TclError, ValueError):
            return self._mask_padding
        return max(0, min(MAX_HEIGHT_PADDING, value))

    def _on_height_padding_changed(self, _event: Any = None) -> None:
        """Rebuild the walkable grid when the heightmap padding changes."""
        value = self._height_padding_value()
        self._height_padding.set(value)
        if value == self._mask_padding:
            return
        self._mask_padding = value
        self._grid_zone_key = None
        self._on_path_option_changed()
        self._schedule_settings_save()

    def _window_values(self) -> dict[str, int] | None:
        """Return the window size and position, or the last saved values."""
        fallback = getattr(self, "_saved_window", None)
        try:
            if self._root.state() == "zoomed":
                # A maximized window is a running state, not a saved size.
                return fallback
            width = int(self._root.winfo_width())
            height = int(self._root.winfo_height())
            pos_x = int(self._root.winfo_x())
            pos_y = int(self._root.winfo_y())
        except (tk.TclError, AttributeError):
            return fallback
        if width <= 1 or height <= 1:
            return fallback
        values = {"width": width, "height": height, "x": pos_x, "y": pos_y}
        self._saved_window = values
        return values

    def _on_window_configured(self, event: Any) -> None:
        """Save the window size and position soon after a change."""
        if event.widget is not self._root:
            return
        self._schedule_settings_save()

    def _overlay_size_name(self) -> str:
        """Return the size name for the chosen label."""
        try:
            label = self._overlay_size.get()
        except (AttributeError, tk.TclError):
            return normalize_overlay_size(None)
        for name, text in OVERLAY_SIZE_LABELS.items():
            if text == label:
                return name
        return normalize_overlay_size(label)

    def _overlay_settings_dict(self) -> dict[str, Any]:
        """Return the overlay values for the settings file."""
        x, y = self._overlay_settings.x, self._overlay_settings.y
        if self._overlay is not None:
            live = self._overlay.settings()
            x, y = live.x, live.y
        return {
            "enabled": bool(self._overlay_enabled.get()),
            "size": self._overlay_size_name(),
            "opacity": clamp_overlay_opacity(self._overlay_opacity.get()),
            "x": x,
            "y": y,
        }

    def _start_overlay(self) -> None:
        """Open the overlay window when the switch is on."""
        if self._overlay is not None:
            return
        self._overlay = RadarOverlay(
            self._root,
            settings=self._overlay_settings,
            on_close=self._on_overlay_closed,
            on_moved=self._on_overlay_moved,
        )
        self._overlay.start()

    def _stop_overlay(self) -> None:
        """Close the overlay window and keep its last place."""
        overlay = getattr(self, "_overlay", None)
        self._overlay = None
        if overlay is not None:
            overlay.close()

    def _on_overlay_closed(self) -> None:
        """Turn the switch off when the user closes the overlay itself."""
        self._overlay = None
        self._overlay_settings = self._overlay_settings.with_values(enabled=False)
        try:
            self._overlay_enabled.set(False)
        except (AttributeError, tk.TclError):
            return
        self._schedule_settings_save()

    def _on_overlay_moved(self, x: int, y: int) -> None:
        """Remember where the user put the overlay."""
        self._overlay_settings = self._overlay_settings.with_values(x=int(x), y=int(y))
        self._schedule_settings_save()

    def _panel_pin_value(self) -> str:
        """Return the saved phone PIN, or an empty string when it is not 4 digits."""
        return normalize_panel_pin(getattr(self, "_panel_pin", ""))

    def _on_panel_pin_changed(self, _event: Any = None) -> None:
        """Keep 4 digits only, and give a new PIN to a running panel."""
        pin = normalize_panel_pin(self._phone_panel_pin.get())
        if not pin:
            # A half typed PIN is not saved; show the value in force again.
            self._phone_panel_pin.set(self._panel_pin)
            self.set_status(f"Phone panel PIN: {self._panel_pin or 'not set'}")
            return
        self._panel_pin = pin
        self._phone_panel_pin.set(pin)
        panel = getattr(self, "_phone_panel", None)
        if panel is not None:
            panel.pin = pin
        self._schedule_settings_save()

    def _on_phone_panel_changed(self, _event: Any = None) -> None:
        """Start or stop the phone panel when the switch changes."""
        if self._phone_panel_on.get():
            self._start_phone_panel()
        else:
            self._stop_phone_panel()
        self._schedule_settings_save()

    def _start_phone_panel(self) -> None:
        """Open the phone page on the local network."""
        if getattr(self, "_phone_panel", None) is not None:
            return
        pin = self._panel_pin_value()
        if not pin:
            self._phone_panel_on.set(False)
            self._panel_url.set("Set a 4 digit PIN first")
            self.set_status("Phone panel needs a 4 digit PIN")
            return
        panel = PhonePanel(self, pin=pin, port=PANEL_PORT)
        try:
            panel.start()
        except OSError as exc:
            self._phone_panel_on.set(False)
            self._panel_url.set(f"Port {PANEL_PORT} is busy")
            self.set_status(f"Phone panel did not start: {exc}")
            return
        self._phone_panel = panel
        self._panel_url.set(panel.url)
        self.set_status(f"Phone panel on: {panel.url}")

    def _stop_phone_panel(self) -> None:
        """Close the phone page and drop its cookies."""
        panel = getattr(self, "_phone_panel", None)
        self._phone_panel = None
        if panel is not None:
            try:
                panel.stop()
            except OSError:
                pass
        url_var = getattr(self, "_panel_url", None)
        if url_var is not None:
            try:
                url_var.set("Off")
            except tk.TclError:
                pass

    def panel_state(self) -> dict[str, Any]:
        """Return the values the phone shows. Safe to call from any thread."""
        return dict(getattr(self, "_panel_state", {}))

    def panel_action(self, action: str) -> str:
        """Queue one phone press for the main thread, and return its reply."""
        try:
            self._root.after(0, lambda: self._run_panel_action(action))
        except (tk.TclError, AttributeError, RuntimeError):
            return "the window is closing"
        return PANEL_REPLIES.get(action, "done")

    def _run_panel_action(self, action: str) -> None:
        """Run one phone press on the main thread, through the app's own code."""
        try:
            if action == "start_auto_move":
                if not self._auto_move_enabled:
                    self.toggle_auto_move()
            elif action == "stop":
                if self._auto_move_enabled:
                    self.toggle_auto_move()
            elif action == "repath":
                self.recompute_path()
            elif action.endswith("_on") or action.endswith("_off"):
                self._set_panel_switch(action)
            self._update_panel_state()
        except tk.TclError:
            return

    def _set_panel_switch(self, action: str) -> None:
        """Set one switch from a phone press, then run the app's own callback."""
        name, _sep, state = action.rpartition("_")
        value = state == "on"
        if name == "overlay":
            self._overlay_enabled.set(value)
            self._on_overlay_setting_changed()
        elif name == "player_alert":
            self._player_alert_enabled.set(value)
            self._on_alert_setting_changed()
        elif name == "rare_alert":
            self._rare_alert_enabled.set(value)
            self._on_alert_setting_changed()
        elif name == "require_mount":
            self._require_mount_to_walk.set(value)
            self._on_mount_walk_setting_changed()

    def _update_panel_state(self) -> None:
        """Copy the values the phone shows. Main thread only, never the server."""
        state = getattr(self, "_panel_state", None)
        if state is None:
            return
        try:
            status = self._status_var.get() or "Waiting for radar packets..."
            auto_move = bool(self._auto_move_enabled)
            overlay = bool(self._overlay_enabled.get())
            player_alert = bool(self._player_alert_enabled.get())
            rare_alert = bool(self._rare_alert_enabled.get())
            require_mount = bool(self._require_mount_to_walk.get())
        except (tk.TclError, AttributeError):
            return
        started_at = getattr(self, "_session_started_at", None)
        seconds = (
            max(0.0, time.monotonic() - started_at)
            if isinstance(started_at, float)
            else 0.0
        )
        with self._lock:
            snapshot = self._latest_snapshot
        state.update(
            status=status,
            session=_session_time_text(seconds),
            rate=_session_rate_text(int(getattr(self, "_session_items", 0)), seconds),
            players=len((snapshot or {}).get("players") or []),
            auto_move=auto_move,
            overlay=overlay,
            player_alert=player_alert,
            rare_alert=rare_alert,
            require_mount=require_mount,
        )

    def _on_overlay_setting_changed(self, _event: Any = None) -> None:
        """Apply the overlay switch, size and opacity, then save them."""
        opacity = clamp_overlay_opacity(self._overlay_opacity.get())
        self._overlay_opacity.set(float(opacity))
        self._overlay_settings = self._overlay_settings.with_values(
            enabled=bool(self._overlay_enabled.get()),
            size=self._overlay_size_name(),
            opacity=opacity,
        )
        if self._overlay_enabled.get():
            self._start_overlay()
            if self._overlay is not None:
                self._overlay.apply_settings(self._overlay_settings)
        else:
            self._stop_overlay()
        self._schedule_settings_save()

    def _update_overlay(self, snapshot: dict[str, Any] | None) -> None:
        """Give the overlay a plain copy of what it draws."""
        overlay = getattr(self, "_overlay", None)
        if overlay is None:
            return
        local_player = (snapshot or {}).get("localPlayer") or {}
        now = time.monotonic()
        alerts: list[OverlayAlert] = []
        if self._rare_alert_started_at is not None and (
            now - self._rare_alert_started_at <= RARE_ALERT_FLASH_SECONDS
        ):
            alerts.append(OverlayAlert("rare", self._overlay_rare_text, now))
        if self._player_alert_active and self._player_alert_shown >= 0:
            alerts.append(
                OverlayAlert("player", f"{self._player_alert_shown} units", now)
            )
        under_attack = bool(local_player.get("underAttack"))
        if under_attack:
            alerts.append(OverlayAlert("attack", "you are under attack", now))
        local: tuple[float, float] | None = None
        if "x" in local_player and "y" in local_player:
            local = (
                float(local_player.get("x", 0.0)),
                float(local_player.get("y", 0.0)),
            )
        route: tuple[tuple[float, float], ...] = ()
        if local is not None:
            route = tuple(self._route_points(*local))
        visible = self._visible_markers(snapshot or {})
        overlay.update_state(
            OverlayState(
                bounds=self._map_alignment.active_bounds,
                zone_id=self._map_alignment.active_zone_id or "",
                image=self._map_alignment.active_image,
                mask_overlay=(
                    self._map_alignment.active_mask_overlay
                    if self._map_alignment.active_mask_is_explicit
                    else None
                ),
                show_map=bool(self._show_map_background.get()),
                show_mask=bool(self._show_height_mask.get()),
                zoom=float(self._zoom_var.get()),
                hx=self._hx + self._pan_x,
                hy=self._hy + self._pan_y,
                local_player=local,
                under_attack=under_attack,
                players=world_points(visible["players"]),
                mobs=world_points(visible["mobs"]),
                resources=world_points(visible["resources"]),
                route=route,
                alerts=tuple(alerts),
            )
        )

    def _save_settings(self) -> None:
        self._settings_save_after = None
        save_settings(self._collect_settings())

    def _schedule_settings_save(self) -> None:
        """Save soon after a change, with one write for a burst of clicks."""
        try:
            if self._settings_save_after is not None:
                self._root.after_cancel(self._settings_save_after)
            self._settings_save_after = self._root.after(400, self._save_settings)
        except (AttributeError, tk.TclError):
            self._settings_save_after = None

    def _on_spell_setting_changed(self, _event: Any = None) -> None:
        self._read_spell_fields()
        self._schedule_settings_save()

    def _on_combat_setting_changed(self, _event: Any = None) -> None:
        variable = getattr(self, "_retreat_health_percent", None)
        if variable is not None:
            try:
                variable.set(str(self._retreat_health_percent_value()))
            except tk.TclError:
                pass
        self._schedule_settings_save()

    def _on_view_setting_changed(self) -> None:
        self._mark_dirty()
        self._schedule_settings_save()

    def _on_zoom_changed(self) -> None:
        self._mark_dirty()
        self._schedule_settings_save()

    def _on_zoom_var_changed(self, *_args: Any) -> None:
        """Update the zoom percent text when the zoom variable changes."""
        self._update_zoom_label()

    def _update_zoom_label(self) -> None:
        """Write the current zoom as a percent into the label by the slider."""
        label = getattr(self, "_zoom_label", None)
        if label is None:
            return
        try:
            label.configure(text=_zoom_percent_text(self._zoom_var.get()))
        except tk.TclError:
            pass

    def _on_path_setting_changed(self) -> None:
        self._on_path_option_changed()
        self._schedule_settings_save()

    def _node_order(self) -> list[str]:
        """Return the typed node priority order, with bad names dropped."""
        try:
            value = self._node_order_var.get()
        except (AttributeError, tk.TclError):
            return []
        return normalize_node_order(value)

    def _apply_node_order_settings(self, data: Any) -> None:
        """Load the saved node priority order into the text field."""
        self._node_order_var.set(", ".join(node_order_from_settings(data)))

    def _on_node_order_changed(self, _event: Any = None) -> None:
        """Clean the typed node order, show it, and save it."""
        self._node_order_var.set(", ".join(self._node_order()))
        self._schedule_settings_save()

    def _prefers_higher_tier(self) -> bool:
        """Return the tier switch, or ``False`` when it is missing."""
        try:
            return bool(self._prefer_higher_tier.get())
        except (AttributeError, tk.TclError):
            return False

    def _on_prefer_higher_tier_changed(self) -> None:
        """Pick again with the new tier rule and save the switch."""
        self._on_path_option_changed()
        self._schedule_settings_save()

    def _min_node_amount_value(self) -> int:
        """Return the charge limit as a whole number from 0 to 50."""
        try:
            value = self._min_node_amount.get()
        except (AttributeError, tk.TclError):
            return DEFAULT_MIN_NODE_AMOUNT
        return normalize_min_node_amount(value)

    def _apply_min_node_amount_settings(self, data: Any) -> None:
        """Load the saved charge limit into the number box."""
        self._min_node_amount.set(min_node_amount_from_settings(data))

    def _on_min_node_amount_changed(self, _event: Any = None) -> None:
        """Clamp the typed charge limit, show it, pick again and save it."""
        value = self._min_node_amount_value()
        self._min_node_amount.set(value)
        self._on_path_option_changed()
        self._schedule_settings_save()

    def _build_rail_block(self, parent: tk.Misc, key: str, title: str) -> tk.Frame:
        """Build one collapsible block and return the frame for its sections."""
        frame = tk.Frame(parent, bg=RAIL_BG)
        frame.pack(side=tk.TOP, fill=tk.X)
        header = tk.Frame(frame, bg=RAIL_BG, cursor="hand2")
        header.pack(side=tk.TOP, fill=tk.X, pady=(0, 3))
        chevron = tk.Label(
            header,
            text=RAIL_OPEN_MARK,
            bg=RAIL_BG,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            cursor="hand2",
        )
        chevron.pack(side=tk.LEFT)
        label = tk.Label(
            header,
            text=title,
            bg=RAIL_BG,
            fg=TEXT_DIM,
            font=FONT_SECTION,
            cursor="hand2",
        )
        label.pack(side=tk.LEFT, padx=(5, 0))
        body = tk.Frame(frame, bg=RAIL_BG)
        body.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))
        for widget in (header, chevron, label):
            widget.bind(
                "<Button-1>", lambda _event, name=key: self._toggle_rail_block(name)
            )
        self._rail_block_bodies[key] = body
        self._rail_block_chevrons[key] = chevron
        self._set_rail_block_open(key, self._rail_block_open.get(key, True))
        return body

    def _toggle_rail_block(self, key: str) -> None:
        """Open or close one rail block and save the state."""
        self._set_rail_block_open(key, not self._rail_block_open.get(key, True))
        self._schedule_settings_save()

    def _set_rail_block_open(self, key: str, open_state: bool) -> None:
        """Show or hide the sections of one block, and mark its heading."""
        body = self._rail_block_bodies.get(key)
        if body is None:
            return
        self._rail_block_open[key] = bool(open_state)
        if open_state:
            body.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))
        else:
            body.pack_forget()
        chevron = self._rail_block_chevrons.get(key)
        if chevron is not None:
            chevron.configure(text=RAIL_OPEN_MARK if open_state else RAIL_CLOSED_MARK)

    def _build_rail(self, parent: tk.Misc) -> None:
        rail = tk.Frame(parent, bg=RAIL_BG)
        rail.pack(side=tk.LEFT, fill=tk.Y)
        tk.Frame(rail, bg=BORDER_SOFT, width=1).pack(side=tk.RIGHT, fill=tk.Y)

        # The rail scrolls, so every section stays reachable on short windows.
        self._rail_scrollbar = ttk.Scrollbar(
            rail, orient="vertical", style="Dark.Vertical.TScrollbar"
        )
        self._rail_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        # The main actions stay pinned; only the settings sections scroll.
        actions = tk.Frame(rail, bg=RAIL_BG)
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(0, 14))
        tk.Frame(actions, bg=BORDER_SOFT, height=1).pack(side=tk.TOP, fill=tk.X, pady=(0, 10))
        self._auto_move_button = AutoMoveButton(
            actions, text="Start auto move", command=self.toggle_auto_move
        )
        self._auto_move_button.pack(side=tk.BOTTOM, fill=tk.X)
        HoverButton(
            actions,
            text="Repath",
            command=self.recompute_path,
            bg=FIELD_BG,
            fg=TEXT,
            border=BORDER,
            hover_bg=FIELD_HOVER,
            hover_fg=ACCENT_BRIGHT,
        ).pack(side=tk.BOTTOM, fill=tk.X, pady=(0, 8))

        canvas = tk.Canvas(
            rail,
            bg=RAIL_BG,
            highlightthickness=0,
            bd=0,
            width=360,
            yscrollcommand=self._rail_scrollbar.set,
        )
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._rail_scrollbar.configure(command=canvas.yview)
        self._rail_canvas = canvas

        holder = tk.Frame(canvas, bg=RAIL_BG)
        self._rail_window = canvas.create_window((0, 0), window=holder, anchor="nw")
        holder.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(self._rail_window, width=event.width),
        )

        inner = tk.Frame(holder, bg=RAIL_BG)
        inner.pack(fill=tk.BOTH, expand=True, padx=16, pady=(14, 14))

        # One frame per block, in the block order. Each section then packs into
        # the body of its block, so the sections keep their own look and order.
        self._rail_block_bodies: dict[str, tk.Frame] = {}
        self._rail_block_chevrons: dict[str, tk.Label] = {}
        rail_blocks: dict[str, tk.Frame] = {}
        for key, title, _open_by_default in RAIL_BLOCKS:
            rail_blocks[key] = self._build_rail_block(inner, key, title)

        view = self._rail_section(rail_blocks["map"], "VIEW")
        view_bg = str(view.cget("bg"))
        buttons = tk.Frame(view, bg=view_bg)
        buttons.pack(fill=tk.X)
        secondary = dict(
            bg=FIELD_BG, fg=TEXT, border=BORDER, hover_bg=FIELD_HOVER, hover_fg=ACCENT_BRIGHT
        )
        HoverButton(
            buttons, text="Fit to screen", command=self.fit_to_screen, **secondary
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        HoverButton(
            buttons, text="Reset view", command=self.reset_view, **secondary
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))

        zoom = tk.Frame(view, bg=view_bg)
        zoom.pack(fill=tk.X, pady=(12, 0))
        tk.Label(zoom, text="Zoom", bg=view_bg, fg=TEXT_DIM, font=FONT_TINY).pack(side=tk.LEFT)
        ValueSlider(
            zoom,
            variable=self._zoom_var,
            minimum=0.1,
            maximum=6.0,
            command=self._on_zoom_changed,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(12, 8))
        self._zoom_label = tk.Label(
            zoom,
            text=_zoom_percent_text(self._zoom_var.get()),
            width=5,
            anchor="e",
            bg=view_bg,
            fg=TEXT_DIM,
            font=FONT_TINY,
        )
        self._zoom_label.pack(side=tk.LEFT)
        # The slider, the mouse wheel, Fit and Reset all write the same
        # variable, so one trace keeps the percent text in step.
        self._zoom_var.trace_add("write", self._on_zoom_var_changed)

        layers = self._rail_section(rail_blocks["map"], "LAYERS")
        for index, (text, variable) in enumerate(
            (
                ("Map background", self._show_map_background),
                ("Height mask", self._show_height_mask),
                ("Labels", self._show_labels),
                ("Players", self._show_players),
                ("Mobs", self._show_mobs),
                ("Resources", self._show_resources),
                ("Chests", self._show_chests),
                ("Objects", self._show_objects),
            )
        ):
            self._check_button(layers, text, variable, self._on_view_setting_changed).grid(
                row=index % 4,
                column=index // 4,
                sticky="w",
                pady=3,
                padx=(0, 10) if index // 4 == 0 else (0, 0),
            )
        layers.columnconfigure(0, minsize=172)
        layers.columnconfigure(1, minsize=128)

        resources = self._rail_section(rail_blocks["radar"], "RESOURCE FILTER")
        combo_field = RoundedField(resources, fill=FIELD_BG, border=BORDER, radius=RADIUS_MD)
        combo_field.pack(fill=tk.X)
        combo = ttk.Combobox(
            combo_field.body,
            textvariable=self._resource_filter,
            values=RESOURCE_FILTERS,
            state="readonly",
            style="Dark.TCombobox",
            font=FONT_UI,
        )
        combo.pack(fill=tk.BOTH, expand=True)
        combo.bind("<<ComboboxSelected>>", lambda _e: self._on_filter_selected())
        combo.bind(
            "<FocusIn>", lambda _e: combo_field.configure(highlightbackground=ACCENT)
        )
        combo.bind(
            "<FocusOut>", lambda _e: combo_field.configure(highlightbackground=BORDER)
        )
        self._check_button(
            resources, "Path to resource", self._path_to_resource, self._on_path_setting_changed
        ).pack(anchor="w", pady=(9, 0))
        self._check_button(
            resources,
            "Prefer higher tier",
            self._prefer_higher_tier,
            self._on_prefer_higher_tier_changed,
        ).pack(anchor="w", pady=(6, 0))

        tiers = self._rail_section(rail_blocks["radar"], "TIERS")
        tiers_bg = str(tiers.cget("bg"))
        for resource_type in RESOURCE_TYPES:
            row = tk.Frame(tiers, bg=tiers_bg)
            row.pack(fill=tk.X, pady=(0, 3))
            tk.Label(
                row,
                text=resource_type.upper(),
                bg=tiers_bg,
                fg=TEXT_FAINT,
                font=FONT_SUB,
                width=7,
                anchor="w",
            ).pack(side=tk.LEFT)
            chips = tk.Frame(row, bg=tiers_bg)
            chips.pack(side=tk.LEFT)
            for tier in TIER_VALUES:
                self._check_button(
                    chips,
                    f"T{tier}",
                    self._tier_vars[resource_type][tier],
                    self._on_tier_changed,
                    chip=True,
                ).pack(side=tk.LEFT, padx=(0, 2))
        self._enchant_row(tiers, tiers_bg, self._enchant_vars, self._on_enchant_changed)

        display = self._rail_section(rail_blocks["radar"], "RADAR FILTER")
        display_bg = str(display.cget("bg"))
        tk.Label(
            display,
            text=(
                "Hides nodes on the map. Auto move ignores this filter. "
                "T4.1 is tier 4 with enchant 1."
            ),
            bg=display_bg,
            fg=TEXT_FAINT,
            font=FONT_TINY,
            wraplength=250,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(0, 6))
        for resource_type in RESOURCE_TYPES:
            row = tk.Frame(display, bg=display_bg)
            row.pack(fill=tk.X, pady=(0, 3))
            tk.Label(
                row,
                text=resource_type.upper(),
                bg=display_bg,
                fg=TEXT_FAINT,
                font=FONT_SUB,
                width=7,
                anchor="w",
            ).pack(side=tk.LEFT)
            chips = tk.Frame(row, bg=display_bg)
            chips.pack(side=tk.LEFT)
            for tier in TIER_VALUES:
                self._check_button(
                    chips,
                    f"T{tier}",
                    self._display_tier_vars[resource_type][tier],
                    self._on_display_tier_changed,
                    chip=True,
                ).pack(side=tk.LEFT, padx=(0, 2))
        self._enchant_row(
            display, display_bg, self._display_enchant_vars, self._on_display_enchant_changed
        )

        overlay_section = self._rail_section(rail_blocks["overlay"], "OVERLAY")
        build_overlay_controls(
            overlay_section,
            enabled_variable=self._overlay_enabled,
            size_variable=self._overlay_size,
            opacity_variable=self._overlay_opacity,
            command=self._on_overlay_setting_changed,
        )

        self._bind_rail_wheel(canvas)

    def _enchant_row(
        self,
        parent: tk.Misc,
        background: str,
        variables: dict[int, tk.BooleanVar],
        command: Callable[[], None],
    ) -> None:
        """Add the enchantment chips: 0 for a base node, 1 to 3 for T4.1 and up."""
        row = tk.Frame(parent, bg=background)
        row.pack(fill=tk.X, pady=(3, 0))
        tk.Label(
            row,
            text="ENCHANT",
            bg=background,
            fg=TEXT_FAINT,
            font=FONT_SUB,
            width=7,
            anchor="w",
        ).pack(side=tk.LEFT)
        chips = tk.Frame(row, bg=background)
        chips.pack(side=tk.LEFT)
        for value in ENCHANT_VALUES:
            self._check_button(
                chips, str(value), variables[value], command, chip=True
            ).pack(side=tk.LEFT, padx=(0, 2))

    def _bind_rail_wheel(self, widget: tk.Misc) -> None:
        """Send the wheel to the rail scroll while the pointer is over it."""
        widget.bind("<MouseWheel>", self._on_rail_wheel)
        for child in widget.winfo_children():
            self._bind_rail_wheel(child)

    def _on_rail_wheel(self, event: tk.Event[Any]) -> str:
        """Scroll the rail and stop the wheel from changing a spinbox value."""
        self._rail_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _legend_marker(self, parent: tk.Misc, color: str, shape: str) -> None:
        mark = tk.Canvas(
            parent, width=14, height=14, bg=str(parent.cget("bg")), highlightthickness=0, bd=0
        )
        mark.pack(side=tk.LEFT, padx=(0, 7))
        radius = 4
        if shape == "square":
            mark.create_rectangle(7 - radius, 7 - radius, 7 + radius, 7 + radius, fill=color, outline="")
        elif shape == "diamond":
            mark.create_polygon(
                7, 7 - radius - 1, 7 + radius + 1, 7, 7, 7 + radius + 1, 7 - radius - 1, 7,
                fill=color,
                outline="",
            )
        elif shape == "triangle":
            mark.create_polygon(
                7, 7 - radius - 1, 7 + radius + 1, 7 + radius, 7 - radius - 1, 7 + radius,
                fill=color,
                outline="",
            )
        else:
            mark.create_oval(
                7 - radius,
                7 - radius,
                7 + radius,
                7 + radius,
                fill=color,
                outline="#FDF4FF" if color == ACCENT else "",
            )

    def _rail_section(self, parent: tk.Misc, title: str) -> tk.Frame:
        block = RoundedFrame(
            parent, fill=PANEL_BG, border=BORDER_SOFT, radius=RADIUS_LG
        )
        block.pack(side=tk.TOP, fill=tk.X, pady=(0, 10))
        tk.Label(
            block, text=title, bg=PANEL_BG, fg=TEXT_FAINT, font=FONT_SECTION
        ).pack(anchor="w", padx=12, pady=(9, 6))
        body = tk.Frame(block, bg=PANEL_BG)
        body.pack(fill=tk.X, padx=12, pady=(0, 10))
        return body

    def _check_button(
        self,
        parent: tk.Misc,
        text: str,
        variable: tk.BooleanVar,
        command: Callable[[], None],
        *,
        chip: bool = False,
    ) -> tk.Widget:
        if chip:
            return ChipButton(parent, text=text, variable=variable, command=command)
        off_image, on_image = checkbox_icons(
            self._root,
            size=14,
            radius=RADIUS_XS,
            gap=8,
            checked=True,
            fill=FIELD_BG,
        )
        parent_bg = getattr(parent, "surface_fill", None) or str(parent.cget("bg"))
        button = tk.Checkbutton(
            parent,
            text=text,
            variable=variable,
            command=command,
            image=off_image,
            selectimage=on_image,
            indicatoron=False,
            compound="left",
            bd=0,
            highlightthickness=0,
            bg=parent_bg,
            activebackground=parent_bg,
            fg=TEXT,
            activeforeground=ACCENT_BRIGHT,
            selectcolor=parent_bg,
            font=FONT_UI,
            anchor="w",
            padx=0,
            pady=2,
            cursor="hand2",
        )
        button.off_image = off_image  # type: ignore[attr-defined]
        button.on_image = on_image  # type: ignore[attr-defined]
        return button

    def _build_canvas_panel(self, parent: tk.Misc) -> None:
        wrapper = tk.Frame(parent, bg=BG)
        wrapper.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=14, pady=14)
        panel = RoundedFrame(
            wrapper, fill=MAP_BG_HEX, border=BORDER, radius=RADIUS_XL
        )
        panel.pack(fill=tk.BOTH, expand=True)

        strip = tk.Frame(panel, bg=PANEL_BG, height=40)
        strip.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(8, 0))
        strip.pack_propagate(False)
        tk.Label(
            strip, text="TACTICAL MAP", bg=PANEL_BG, fg=TEXT, font=FONT_SECTION
        ).pack(side=tk.LEFT, padx=(16, 0))
        tk.Label(
            strip,
            text="DRAG TO PAN   ·   SCROLL TO ZOOM   ·   RIGHT-CLICK A RESOURCE TO TARGET",
            bg=PANEL_BG,
            fg=TEXT_FAINT,
            font=FONT_SUB,
        ).pack(side=tk.RIGHT, padx=(0, 16))
        tk.Frame(panel, bg=BORDER_SOFT, height=1).pack(
            side=tk.TOP, fill=tk.X, padx=8
        )

        self._canvas = tk.Canvas(
            panel,
            bg=MAP_BG_HEX,
            highlightthickness=0,
            bd=0,
        )
        self._canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        self._canvas.bind("<Configure>", lambda _event: self._mark_dirty())
        self._canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self._canvas.bind("<ButtonPress-1>", self._on_drag_start)
        self._canvas.bind("<B1-Motion>", self._on_drag_move)
        self._canvas.bind("<ButtonRelease-1>", self._on_drag_end)
        self._canvas.bind("<Button-3>", self._on_right_click)
        self._canvas.bind("<Motion>", self._on_mouse_move)
        self._canvas.bind("<Double-Button-1>", lambda _event: self.reset_view())

    def _animate_ui(self) -> None:
        """Pulse the brand mark and the local player halo (visual only)."""
        try:
            self._pulse_phase = (self._pulse_phase + 0.16) % (2.0 * math.pi)
            glow = (math.sin(self._pulse_phase) + 1.0) / 2.0
            if self._brand_mark is not None:
                self._brand_mark.itemconfigure("core", fill=blend_hex(ACCENT, ACCENT_BRIGHT, glow))
            if self._canvas_has_player:
                self._canvas.itemconfigure(
                    "player_halo",
                    outline=blend_hex("#4A0D5C", ACCENT, glow),
                    width=1.0 + 1.5 * glow,
                )
            self._root.after(60, self._animate_ui)
        except tk.TclError:
            return

    def _alert_range_value(self) -> float:
        """Return the player alert range, clamped to the allowed values."""
        try:
            value = float(self._player_alert_range.get())
        except (tk.TclError, ValueError):
            return PLAYER_ALERT_RANGE_DEFAULT
        if not math.isfinite(value):
            return PLAYER_ALERT_RANGE_DEFAULT
        return max(PLAYER_ALERT_RANGE_MIN, min(PLAYER_ALERT_RANGE_MAX, value))

    def _on_alert_setting_changed(self, _event: Any = None) -> None:
        """Clamp the alert range and hide a live alert when the feature is off."""
        self._player_alert_range.set(self._alert_range_value())
        if not self._player_alert_enabled.get():
            self._hide_player_alert()
        self._schedule_settings_save()

    def _on_log_setting_changed(self) -> None:
        """Save the debug log switch."""
        self._schedule_settings_save()

    def _on_mount_walk_setting_changed(self) -> None:
        """Save the mount switch, and let a walk start again when it turns off."""
        if not self._require_mount_to_walk.get():
            self._mount_gate_reset()
        self._schedule_settings_save()

    def _on_avoid_mobs_changed(self) -> None:
        """Recompute the route with the new Avoid mobs setting."""
        self._on_path_option_changed()
        self._schedule_settings_save()

    def _nearest_player_distance(self, snapshot: dict[str, Any]) -> float | None:
        """Return the distance to the closest other player, or ``None``."""
        local_player = snapshot.get("localPlayer") or {}
        if "x" not in local_player or "y" not in local_player:
            return None
        lx = float(local_player.get("x", 0.0))
        ly = float(local_player.get("y", 0.0))
        own_id = local_player.get("id")
        nearest: float | None = None
        for player in snapshot.get("players") or []:
            if own_id is not None and player.get("id") == own_id:
                continue
            try:
                px = float(player.get("x"))
                py = float(player.get("y"))
            except (TypeError, ValueError):
                continue
            distance = math.hypot(px - lx, py - ly)
            if nearest is None or distance < nearest:
                nearest = distance
        return nearest

    def _update_player_alert(self, snapshot: dict[str, Any]) -> None:
        """Ring, flash the header and show the distance for a nearby player."""
        if not self._player_alert_enabled.get() or self._snapshot_is_stale():
            self._hide_player_alert()
            return
        distance = self._nearest_player_distance(snapshot)
        if distance is None or distance > self._alert_range_value():
            self._hide_player_alert()
            return

        now = time.monotonic()
        if not self._player_alert_active:
            self._player_alert_active = True
            self._player_alert_last_bell = None
            self._player_alert_lit = True
            self._player_alert_last_blink = now
            self._player_alert_shown = -1
            if self._alert_badge is not None:
                self._alert_badge.pack(side=tk.RIGHT, padx=(0, 10))
        if self._player_alert_last_bell is None or (
            now - self._player_alert_last_bell >= PLAYER_ALERT_BELL_SECONDS
        ):
            self._player_alert_last_bell = now
            self._ring_bell()
        if now - self._player_alert_last_blink >= PLAYER_ALERT_BLINK_SECONDS:
            self._player_alert_last_blink = now
            self._player_alert_lit = not self._player_alert_lit
        self._paint_player_alert(distance)

    def _paint_player_alert(self, distance: float) -> None:
        """Show the distance and toggle the header flash colors."""
        rounded = int(round(distance))
        if rounded != self._player_alert_shown and self._alert_label is not None:
            self._player_alert_shown = rounded
            self._alert_label.configure(text=f"PLAYER · {rounded}")
        lit = self._player_alert_lit
        badge_bg = blend_hex(DANGER, HEADER_BG, 0.45) if lit else FIELD_BG
        try:
            if self._alert_badge is not None:
                self._alert_badge.configure(
                    bg=badge_bg,
                    highlightbackground=DANGER if lit else blend_hex(DANGER, HEADER_BG, 0.55),
                )
            if self._alert_dot is not None:
                self._alert_dot.configure(bg=badge_bg)
                self._alert_dot.itemconfigure("all", fill=DANGER if lit else "#7F1D1D")
            if self._alert_label is not None:
                self._alert_label.configure(bg=badge_bg, fg=DANGER if lit else TEXT_DIM)
            if self._header_border is not None:
                self._header_border.configure(bg=DANGER if lit else BORDER_SOFT)
        except tk.TclError:
            return

    def _hide_player_alert(self) -> None:
        """Clear the player alert badge and the header flash."""
        if not self._player_alert_active:
            return
        self._player_alert_active = False
        self._player_alert_shown = -1
        self._player_alert_lit = False
        self._player_alert_last_bell = None
        try:
            if self._alert_badge is not None:
                self._alert_badge.pack_forget()
            if self._header_border is not None:
                self._header_border.configure(bg=BORDER_SOFT)
        except tk.TclError:
            return

    def _alert_sound_settings(self) -> tuple[str, int, bool]:
        """Return the chosen sound, its volume and the mute switch."""
        volume_var = getattr(self, "_sound_volume", None)
        muted_var = getattr(self, "_sound_muted", None)
        sound = self._selected_sound()
        volume = clamp_volume(
            volume_var.get() if volume_var is not None else DEFAULT_VOLUME
        )
        muted = bool(muted_var.get()) if muted_var is not None else False
        return sound, volume, muted

    def _selected_sound(self) -> str:
        """Return the sound name for the chosen label."""
        try:
            label = self._sound_var.get()
        except (AttributeError, tk.TclError):
            return DEFAULT_SOUND
        for name, text in SOUND_LABELS.items():
            if text == label:
                return name
        return normalize_sound(label)

    def _sound_volume_value(self) -> int:
        """Return the alert volume as a whole number from 0 to 100."""
        try:
            value = self._sound_volume.get()
        except (AttributeError, tk.TclError, ValueError):
            return DEFAULT_VOLUME
        return clamp_volume(value)

    def _ring_bell(self) -> None:
        """Play the chosen alert sound for every alert in the app."""
        sound, volume, muted = self._alert_sound_settings()
        if muted or volume <= 0:
            return
        play_alert(sound, volume, bell=self._root.bell)

    def _on_sound_setting_changed(self, _event: Any = None) -> None:
        """Save the alert sound choice, volume and mute switch."""
        self._schedule_settings_save()

    def _on_sound_volume_changed(self, *_args: Any) -> None:
        """Keep the volume percent text in step with the slider."""
        label = getattr(self, "_sound_volume_label", None)
        if label is None:
            return
        try:
            label.configure(text=_volume_percent_text(self._sound_volume.get()))
        except tk.TclError:
            return

    def _test_sound(self) -> None:
        """Play the chosen alert sound at the chosen volume."""
        sound, volume, muted = self._alert_sound_settings()
        self._ring_bell()
        if muted or volume <= 0:
            self.set_status("Sound test: muted")
            return
        self.set_status(
            f"Sound test: {SOUND_LABELS[sound]} at {volume}%"
        )

    def _update_rare_alert(self, snapshot: dict[str, Any] | None) -> None:
        """Ring and flash when a rare node or a boss shows on the radar."""
        now = time.monotonic()
        if not self._rare_alert_enabled.get():
            if self._rare_alert_started_at is not None:
                self._rare_alert_started_at = now - RARE_ALERT_FLASH_SECONDS
                self._paint_rare_alert(now)
            return
        found = self._find_rare_target(snapshot) if snapshot is not None else None
        if found is not None:
            key = (found.get("kind"), found.get("id"))
            stamp = self._rare_alert_ids.get(key)
            if stamp is None or now - stamp >= RARE_ALERT_MEMORY_SECONDS:
                self._remember_rare_alert(key, now)
                self._ring_bell()
                self._rare_alert_started_at = now
                self._overlay_rare_text = _rare_alert_label(found)
                self._log("rare alert", _rare_alert_label(found))
                self.set_status(f"Rare alert: {_rare_alert_label(found)}")
        self._paint_rare_alert(now)

    def _find_rare_target(self, snapshot: dict[str, Any]) -> dict[str, Any] | None:
        """Return the first rare node or boss in the snapshot, or None."""
        for resource in snapshot.get("resources") or []:
            if _is_rare_resource(resource):
                return resource
        for mob in snapshot.get("mobs") or []:
            if _is_boss_mob(mob):
                return mob
        return None

    def _remember_rare_alert(self, key: tuple[Any, Any], now: float) -> None:
        """Remember one alerted entity, and keep the memory small."""
        self._rare_alert_ids = {
            old_key: stamp
            for old_key, stamp in self._rare_alert_ids.items()
            if now - stamp < RARE_ALERT_MEMORY_SECONDS
        }
        if len(self._rare_alert_ids) >= RARE_ALERT_MAX_REMEMBERED:
            self._rare_alert_ids.clear()
        self._rare_alert_ids[key] = now

    def _paint_rare_alert(self, now: float) -> None:
        """Blink the header border like the player alert, then restore it."""
        started = self._rare_alert_started_at
        if started is None:
            return
        border = getattr(self, "_header_border", None)
        if now - started >= RARE_ALERT_FLASH_SECONDS:
            self._rare_alert_started_at = None
            if border is not None and not self._player_alert_active:
                try:
                    border.configure(bg=BORDER_SOFT)
                except tk.TclError:
                    return
            return
        if border is None or self._player_alert_active:
            return
        lit = int((now - started) / PLAYER_ALERT_BLINK_SECONDS) % 2 == 0
        try:
            border.configure(bg=DANGER if lit else BORDER_SOFT)
        except tk.TclError:
            return

    def _update_feed_indicator(self) -> None:
        """Show whether radar snapshots are arriving, waiting, or stale."""
        with self._lock:
            received_at = self._last_snapshot_received_at
        if received_at is None:
            state = "waiting"
            color = WARNING
        elif time.monotonic() - received_at > GAMEPAD_SNAPSHOT_TIMEOUT_SECONDS:
            state = "stale"
            color = DANGER
        else:
            state = "live"
            color = SUCCESS
        if state == self._feed_state:
            return
        self._feed_state = state
        label = {
            "waiting": "RADAR WAITING",
            "live": "RADAR LIVE",
            "stale": "RADAR STALE",
        }[state]
        try:
            if self._feed_dot is not None:
                self._feed_dot.itemconfigure("all", fill=color)
            if self._feed_label is not None:
                self._feed_label.configure(text=label, fg=color)
            if self._feed_badge is not None:
                self._feed_badge.configure(highlightbackground=blend_hex(color, HEADER_BG, 0.55))
        except tk.TclError:
            return

    def current_movement_state(self) -> tuple[list[str], dict[str, Any] | None, bool, list[GridPoint]]:
        """Return ``(active_directions, target_resource, arrived, remaining_waypoints)``."""
        return (
            list(self._active_dirs),
            dict(self._target_resource) if self._target_resource is not None else None,
            self._path_arrived,
            list(self._waypoints),
        )

    def _on_tier_changed(self) -> None:
        self._schedule_settings_save()
        """Show the ticked types in the filter, and route to all of them.

        With no tier ticked the filter reads ``all``. With one or more types ticked
        it lists them, for example ``fiber + log``, and pathing uses only the ticked
        tiers of those types.
        """
        ticked = [name for name in RESOURCE_TYPES if self._ticked_tiers().get(name)]
        self._resource_filter.set(" + ".join(ticked) if ticked else "all")
        self._on_path_option_changed()

    def _on_enchant_changed(self) -> None:
        """Route to nodes with the ticked enchantments only."""
        self._schedule_settings_save()
        self._on_path_option_changed()

    def _on_display_tier_changed(self) -> None:
        """Redraw the radar with the new marker filter; auto move is unchanged."""
        self._schedule_settings_save()
        self._mark_dirty()

    def _on_display_enchant_changed(self) -> None:
        """Redraw the radar with the new enchantment filter; auto move is unchanged."""
        self._schedule_settings_save()
        self._mark_dirty()

    def _on_filter_selected(self) -> None:
        self._schedule_settings_save()
        """A dropdown pick drops the tier boxes: all tiers of one type, or all."""
        for tiers in self._tier_vars.values():
            for variable in tiers.values():
                variable.set(False)
        self._on_path_option_changed()

    def _filter_types(self) -> set[str] | None:
        """Return the resource types to path to, or ``None`` for every type."""
        ticked = {name for name, tiers in self._ticked_tiers().items() if tiers}
        if ticked:
            return ticked
        value = getattr(self, "_resource_filter", None)
        getter = getattr(value, "get", None)
        if callable(getter):
            try:
                value = getter()
            except tk.TclError:
                return None
        if value in RESOURCE_TYPES:
            return {value}
        return None

    def _node_filter_options(
        self, *, apply_min_amount: bool = True, display: bool = False
    ) -> dict[str, Any]:
        """Return the keyword options for the shared node filter."""
        if display:
            return {
                "allowed_types": None,
                "ticked_tiers": self._display_ticked_tiers(),
                "ticked_enchants": self._display_ticked_enchants(),
                "min_amount": None,
            }
        return {
            "allowed_types": self._filter_types(),
            "ticked_tiers": self._ticked_tiers(),
            "ticked_enchants": self._ticked_enchants(),
            "min_amount": (
                self._min_node_amount_value() if apply_min_amount else None
            ),
        }

    def _filtered_node_resources(
        self,
        snapshot: Mapping[str, Any],
        *,
        apply_min_amount: bool = True,
        display: bool = False,
    ) -> list[dict[str, Any]]:
        """Return the resource nodes that pass the shared node filter.

        The node type selection, the tier ticks, the enchantment ticks and the
        charge limit ``min_node_amount`` all live in :func:`filter_nodes`.
        The GUI list, the route target and every pick read this same filter.
        """
        return [
            item
            for item in filter_nodes(
                snapshot.get("resources") or [],
                **self._node_filter_options(
                    apply_min_amount=apply_min_amount, display=display
                ),
            )
        ]

    def _allowed_node_by_id(
        self,
        snapshot: Mapping[str, Any],
        node_id: Any,
        *,
        apply_min_amount: bool = True,
        skip_empty: bool = False,
    ) -> dict[str, Any] | None:
        """Return the live node with ``node_id`` that passes the node filter."""
        if node_id is None:
            return None
        for item in self._filtered_node_resources(
            snapshot, apply_min_amount=apply_min_amount
        ):
            if item.get("id") != node_id:
                continue
            if skip_empty:
                amount = _node_amount(snapshot, item)
                if amount is not None and amount <= 0:
                    return None
            return dict(item)
        return None

    def _target_node_visible(
        self,
        target: Mapping[str, Any] | None,
        snapshot: Mapping[str, Any],
        *,
        apply_min_amount: bool = True,
    ) -> bool:
        """Return True when a node target passes the current node filter."""
        if not isinstance(target, Mapping):
            return False
        if target.get("kind") == "point":
            return True
        return (
            self._allowed_node_by_id(
                snapshot,
                target.get("id"),
                apply_min_amount=apply_min_amount,
            )
            is not None
        )

    def _clear_route_state(self) -> None:
        """Drop every stored route, so no line or stick input stays behind."""
        self._selected_resource_id = None
        self._target_resource = None
        self._clear_prepath()
        self._path_goal_grid = None
        self._waypoints = []
        self._route_direct = False
        self._active_dirs = []
        self._active_speed = 1.0
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._progress_target_id = None
        self._last_progress_position = None
        self._last_progress_at = None
        self._route_mob_signature = None
        self._route_mob_repath_at = None

    def _clear_gather_state(self) -> None:
        """Drop the gather state of a node that is no longer the target."""
        self._gather_target = None
        self._gather_cluster_ids = set()
        self._gather_vicinity_ids = set()
        self._gather_presses = 0
        self._gather_corrections = 0
        self._gather_press_pending = False
        self._gather_dry_presses = 0
        self._gather_started_at = None
        self._gather_amount = None
        self._gather_last_progress_at = None
        self._gather_next_press_at = None
        self._gather_resume_needed = False
        self._gather_inventory = {}
        self._gather_last_item_at = None
        self._gather_last_press_at = None
        self._gather_nearby_amounts = {}
        self._gather_harvested_id = None
        self._gather_selected_started = False
        self._gather_wrong_retries = 0
        self._gather_wrong_next_at = None
        self._gather_check_logged = None
        self._remount_deadline = None
        self._clear_ability_node()

    def _drop_hidden_target(
        self, target: Mapping[str, Any], snapshot: Mapping[str, Any] | None = None
    ) -> None:
        """Drop a target hidden by the node filter and pick the next node."""
        label = _resource_label(dict(target))
        self._clear_gather_state()
        self._clear_route_state()
        self._auto_move_phase = "travel"
        self._log("target hidden", f"{label}: no longer matches the node filter")
        self.set_status(f"{label} no longer matches the node filter; picking next node")
        if isinstance(snapshot, Mapping) and self._auto_move_enabled:
            self._prepare_next_path(dict(snapshot))
            self._apply_prepath()

    def _on_path_option_changed(self) -> None:
        self._selected_resource_id = None
        self._unreachable_ids.clear()
        self._no_route_set().clear()
        self._waypoints = []
        self._route_direct = False
        self._path_goal_grid = None
        self._active_dirs = []
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._active_speed = 1.0
        self._clear_prepath()
        self._route_mob_signature = None
        self._route_mob_repath_at = None
        if not self._path_to_resource.get() and self._auto_move_enabled:
            self._auto_move_enabled = False
            self._auto_move_phase = "travel"
            self._gather_target = None
            self._auto_move_button.configure(text="Start auto move")
            self.set_status("Auto movement stopped: pathfinding disabled")
        self._update_virtual_gamepad()
        self._mark_dirty()

    def start_game(self) -> None:
        """Start the game client once and hold the button until the feed is live."""
        if self._game_starting_at is not None:
            self.set_status("Game is starting; wait for the radar feed")
            return
        if self._game_is_running():
            self.set_status("Game is already running")
            return
        self._set_game_start_busy(True)
        try:
            executable, process = launch_game(self._game_path)
        except (OSError, RuntimeError) as exc:
            self._set_game_start_busy(False)
            self.set_status(f"Could not start the game: {exc}")
            return
        self._game_process = process
        self._game_starting_at = time.monotonic()
        self.set_status(f"Starting game: {executable.name}")

    def _feed_is_live(self) -> bool:
        """Return True when radar snapshots arrived just now."""
        with self._lock:
            received_at = self._last_snapshot_received_at
        return (
            received_at is not None
            and time.monotonic() - received_at <= GAMEPAD_SNAPSHOT_TIMEOUT_SECONDS
        )

    def _game_is_running(self) -> bool:
        """Return True when the launched game or its radar feed is still up."""
        process = self._game_process
        if process is not None and process.poll() is None:
            return True
        return self._feed_is_live()

    def _set_game_start_busy(self, busy: bool) -> None:
        """Change only the label and the state of the Start game button."""
        button = self._game_start_button
        if button is None:
            return
        try:
            button.configure(
                text="Starting…" if busy else "Start game",
                state=tk.DISABLED if busy else tk.NORMAL,
            )
        except tk.TclError:
            return

    def _update_game_start(self) -> None:
        """Free the Start game button when the feed is live or the wait ends."""
        started_at = self._game_starting_at
        if started_at is None:
            return
        if self._feed_is_live():
            self._game_starting_at = None
            self._set_game_start_busy(False)
            self.set_status("Game started; radar feed is live")
            return
        if time.monotonic() - started_at >= GAME_START_TIMEOUT_SECONDS:
            self._game_starting_at = None
            self._set_game_start_busy(False)
            self.set_status(
                f"Game start timed out after {GAME_START_TIMEOUT_SECONDS:.0f} s; "
                "the radar feed is not live"
            )

    def _on_escape_key(self, _event: Any = None) -> None:
        """Stop auto move with Esc, through the same path as the Stop button."""
        if not self._auto_move_enabled:
            return
        self.toggle_auto_move()

    def toggle_auto_move(self) -> None:
        self._release_cast()
        if self._auto_move_enabled:
            self._auto_move_enabled = False
            self._auto_move_phase = "travel"
            self._gather_target = None
            self._remount_deadline = None
            self._combat_pause_active = False
            self._clear_fight()
            self._clear_defense_flags()
            self._defense_resume_node_id = None
            self._gather_resume_needed = False
            self._clear_prepath()
            self._clear_ability_node()
            self._mount_lost = False
            self._auto_move_button.configure(text="Start auto move")
            self.set_status("Auto movement stopped")
            self._log("stop", "manual stop")
            self._walk_point = None
            self._update_virtual_gamepad()
            return

        if self._ensure_virtual_gamepad() is None:
            return

        self._auto_move_enabled = True
        self._auto_move_phase = "travel"
        self._gather_target = None
        self._remount_deadline = None
        self._combat_pause_active = False
        self._clear_fight()
        self._clear_defense_flags()
        self._defense_resume_node_id = None
        self._gather_resume_needed = False
        self._clear_prepath()
        self._mount_gate_reset()
        self._mount_lost = False
        self._clear_ability_node()
        self._under_attack_alert_active = False
        self._auto_move_button.configure(text="Stop auto move")
        try:
            focused = bring_game_to_front(getattr(self, "_game_process", None))
        except OSError:
            focused = False
        self.set_status(
            "Auto movement active"
            if focused
            else "Auto movement active; could not focus the game window"
        )
        self._update_virtual_gamepad()

    def _ensure_virtual_gamepad(self) -> VirtualXboxGamepad | None:
        """Return the virtual pad, and create it on first use with a retry.

        The ViGEmBus driver can need a moment before it accepts a new pad, so a
        failed first try is repeated once instead of leaving the first Start
        without a controller.
        """
        if self._virtual_gamepad is not None:
            return self._virtual_gamepad
        last_error: Exception | None = None
        for attempt in range(GAMEPAD_CREATE_TRIES):
            try:
                gamepad = VirtualXboxGamepad()
            except (OSError, RuntimeError) as exc:
                last_error = exc
            else:
                self._virtual_gamepad = gamepad
                return gamepad
            if attempt + 1 < GAMEPAD_CREATE_TRIES:
                time.sleep(GAMEPAD_CREATE_RETRY_SECONDS)
        self.set_status(f"Auto movement unavailable: {last_error}")
        return None

    def _update_virtual_gamepad(self) -> None:
        if self._cast_spec is not None and self._virtual_gamepad is not None:
            try:
                self._virtual_gamepad.release()
            except (OSError, RuntimeError) as exc:
                self._stop_auto_move(f"Auto movement stopped: {exc}")
            return
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return
        if (
            not self._auto_move_enabled
            or (self._combat_pause_active and not getattr(self, "_defense_retreating", False))
            or (
                getattr(self, "_defense_active", False)
                and not getattr(self, "_defense_retreating", False)
            )
            or self._ability_holding()
            or not self._path_to_resource.get()
            or self._path_arrived
            or self._path_unreachable
            or not self._active_dirs
            or not getattr(self, "_walk_mount_ok", True)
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

    def _stop_auto_move(self, status: str, *, error: bool = True) -> None:
        self._log("error" if error else "stop", status)
        self._walk_point = None
        self._route_direct = False
        self._release_cast()
        self._auto_move_enabled = False
        self._auto_move_phase = "travel"
        self._combat_pause_active = False
        self._clear_fight()
        self._clear_defense_flags()
        self._defense_resume_node_id = None
        self._clear_mount_return()
        self._clear_ability_node()
        self._gather_resume_needed = False
        self._gather_target = None
        self._gather_cluster_ids = set()
        self._gather_vicinity_ids = set()
        self._gather_presses = 0
        self._gather_corrections = 0
        self._gather_press_pending = False
        self._gather_dry_presses = 0
        self._gather_started_at = None
        self._gather_amount = None
        self._gather_last_progress_at = None
        self._gather_next_press_at = None
        self._gather_nearby_amounts = {}
        self._gather_harvested_id = None
        self._gather_selected_started = False
        self._gather_wrong_retries = 0
        self._gather_wrong_next_at = None
        self._gather_check_logged = None
        self._clear_prepath()
        self._mount_gate_reset()
        self._mount_lost = False
        self._auto_move_button.configure(text="Start auto move")
        self.set_status(status)

    def _fight_alert_range(self) -> float:
        """Return the alert range used to measure the fight target."""
        try:
            return self._alert_range_value()
        except (AttributeError, tk.TclError):
            return PLAYER_ALERT_RANGE_DEFAULT

    def _closest_mob(self, snapshot: dict[str, Any]) -> dict[str, Any] | None:
        """Return the closest mob inside the alert range, or None."""
        local_player = snapshot.get("localPlayer") or {}
        try:
            lpx = float(local_player.get("x"))
            lpy = float(local_player.get("y"))
        except (TypeError, ValueError):
            return None
        closest: dict[str, Any] | None = None
        closest_distance = self._fight_alert_range()
        for mob in snapshot.get("mobs") or []:
            distance = _mob_distance(snapshot, mob)
            if distance is not None and distance <= closest_distance:
                closest = mob
                closest_distance = distance
        return closest

    def _live_fight_mob(self, snapshot: dict[str, Any]) -> dict[str, Any] | None:
        """Return the fight target from the live feed, or None when gone.

        A player can be an attacker too, so both the mob and player buckets
        are checked.
        """
        target_id = getattr(self, "_fight_target_id", None)
        if target_id is None:
            return None
        own_id = (snapshot.get("localPlayer") or {}).get("id")
        for bucket in ("mobs", "players"):
            for marker in snapshot.get(bucket) or []:
                if marker.get("id") == target_id and marker.get("id") != own_id:
                    return marker
        return None

    def _health_is_normal(self, local_player: dict[str, Any], now: float) -> bool:
        """Return True when the health stayed normal for a short time."""
        health = _health_value(local_player)
        max_health = local_player.get("maxHealth")
        at_full = (
            health is not None
            and isinstance(max_health, (int, float))
            and not isinstance(max_health, bool)
            and float(max_health) > 0.0
            and health >= float(max_health)
        )
        if not at_full:
            self._fight_full_health_at = None
            return False
        if self._fight_full_health_at is None:
            self._fight_full_health_at = now
            return False
        return now - self._fight_full_health_at >= FIGHT_FULL_HEALTH_SECONDS

    def _defense_snapshot_elapsed(self, now: float) -> float:
        """Return the time since the GUI received the latest snapshot."""
        received_at = getattr(self, "_last_snapshot_received_at", None)
        if received_at is None:
            return 0.0
        return max(0.0, now - float(received_at))

    def _defense_recent_attacker_ids(
        self, feed: dict[str, Any], now: float
    ) -> set[int]:
        """Return attacker ids whose last hit is inside the hit lifetime."""
        attackers = defense_rules.feed_attackers(feed)
        if not defense_rules.feed_has_attacker_ages(feed):
            return set(attackers)
        ages = defense_rules.feed_attacker_ages(feed)
        elapsed = self._defense_snapshot_elapsed(now)
        recent: set[int] = set()
        for attacker_id in attackers:
            age = ages.get(attacker_id)
            if age is None:
                continue
            if age + elapsed <= DEFENSE_ATTACKER_HIT_TTL_SECONDS:
                recent.add(attacker_id)
        return recent

    def _defense_fresh_hit(
        self, snapshot: dict[str, Any], feed: dict[str, Any], now: float
    ) -> bool:
        """Return True when a hit happened within the hit lifetime.

        A fresh recorded attacker hit is enough, even when its id does not
        match a nearby marker. When no attacker id is recorded, a fresh
        ``underAttack`` value from the snapshot also counts. Stale hit ages
        never count.
        """
        if defense_rules.feed_has_attacker_ages(feed):
            if self._defense_recent_attacker_ids(feed, now):
                return True
            local_player = snapshot.get("localPlayer") or {}
            if not bool(local_player.get("underAttack")):
                return False
            last_damaged = local_player.get("lastDamagedMs")
            captured_at = snapshot.get("capturedAtMs")
            if (
                isinstance(last_damaged, int)
                and not isinstance(last_damaged, bool)
                and isinstance(captured_at, int)
                and not isinstance(captured_at, bool)
            ):
                age = max(0, captured_at - last_damaged) / 1000.0
                age += self._defense_snapshot_elapsed(now)
                return age <= DEFENSE_ATTACKER_HIT_TTL_SECONDS
            return False
        if self._defense_recent_attacker_ids(feed, now):
            return True
        local_player = snapshot.get("localPlayer") or {}
        return bool(local_player.get("underAttack"))

    def _defense_live_attackers(
        self,
        snapshot: dict[str, Any],
        feed: dict[str, Any],
        now: float,
        near: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Return live, near markers with a recent hit in the feed."""
        recent = self._defense_recent_attacker_ids(feed, now)
        if not recent:
            return []
        if near is None:
            near = self._near_hostiles(snapshot)
        return [target for target in near if target.get("id") in recent]

    def _tracked_target_gone(
        self, snapshot: dict[str, Any], feed: dict[str, Any], now: float
    ) -> bool:
        """Return True when the tracked target is dead, far or has not hit lately."""
        target_ids: list[Any] = []
        for name in ("_fight_target_id", "_defense_target_id"):
            value = getattr(self, name, None)
            if value is not None and value not in target_ids:
                target_ids.append(value)
        if not target_ids:
            return False
        dead = defense_rules.feed_dead_ids(feed)
        if defense_rules.feed_has_attacker_ages(feed):
            if not self._defense_fresh_hit(snapshot, feed, now):
                return True
        alert_range = self._fight_alert_range()
        own_id = (snapshot.get("localPlayer") or {}).get("id")
        for bucket in ("mobs", "players"):
            for marker in snapshot.get(bucket) or []:
                marker_id = marker.get("id")
                if marker_id not in target_ids or marker_id == own_id:
                    continue
                if marker_id in dead:
                    continue
                health = marker.get("health")
                if (
                    isinstance(health, (int, float))
                    and not isinstance(health, bool)
                    and float(health) <= 0.0
                ):
                    # Dead or unconscious.
                    continue
                distance = _mob_distance(snapshot, marker)
                if distance is None or distance > alert_range:
                    continue
                return False
        return True

    def _defense_target_valid(
        self, snapshot: dict[str, Any], feed: dict[str, Any], now: float
    ) -> bool:
        """Return True while the defense target is alive, near and a recent hit."""
        if getattr(self, "_defense_target_id", None) is None:
            return False
        if not self._defense_fresh_hit(snapshot, feed, now):
            return False
        return self._defense_target_alive(snapshot, feed, now)

    def _fight_is_over(self, snapshot: dict[str, Any], now: float) -> bool:
        """Return True when the fight with the tracked target has ended.

        A target that is dead, unconscious, far away or has not hit the
        character for a few seconds is gone. This wins over a stale
        InCombatStateUpdate (event 277) flag, so an old hit cannot pin the
        bot in a fight with no live attacker. With no live attacker left the
        fight ends and the bot can remount and return to the node.
        """
        feed = defense_rules.combat_feed(snapshot)
        if self._tracked_target_gone(snapshot, feed, now):
            return True
        in_combat = defense_rules.feed_in_combat(feed)
        if in_combat is True:
            if defense_rules.feed_has_attacker_ages(feed):
                return not self._defense_fresh_hit(snapshot, feed, now)
            return False
        if in_combat is False:
            return True
        local_player = snapshot.get("localPlayer") or {}
        if not bool(local_player.get("underAttack")) and not defense_rules.feed_attackers(feed):
            return True
        return self._health_is_normal(local_player, now)

    def _clear_fight(self) -> None:
        """Drop the fight state, so the next mob starts a clean fight.

        A new fight must not inherit the target, the flag or the spell
        cooldowns of the last one.
        """
        self._fight_active = False
        self._fight_target_id = None
        self._fight_target_kind = None
        self._fight_full_health_at = None
        cooldowns = getattr(self, "_combat_cooldowns", None)
        if cooldowns is not None:
            cooldowns.reset()
        self._next_action_at = 0.0

    def _begin_fight(self, snapshot: dict[str, Any]) -> None:
        """Start a clean fight, with the attacker or the closest hostile."""
        self._clear_fight()
        self._fight_active = True
        self._fight_flag_latched = False
        if self._auto_defense_on():
            if self._defense_ready_to_target(snapshot):
                feed = defense_rules.combat_feed(snapshot)
                target = self._choose_defense_target(snapshot, feed)
                self._fight_target_id = None if target is None else target.get("id")
                self._fight_target_kind = None if target is None else target.get("kind")
                self._defense_target_id = self._fight_target_id
                self._defense_target_kind = self._fight_target_kind
            else:
                # Mounted or still dismounting: pick no target yet.
                self._fight_target_id = None
                self._fight_target_kind = None
                self._defense_target_id = None
                self._defense_target_kind = None
        else:
            mob = self._closest_mob(snapshot)
            self._fight_target_id = None if mob is None else mob.get("id")
            self._fight_target_kind = "mob" if mob is not None else None
        self._fight_last_health = _health_value(snapshot.get("localPlayer") or {})

    def _update_fight_state(self, snapshot: dict[str, Any]) -> bool:
        """Return True while the bot is in a fight, and end the fight at once.

        The radar keeps ``underAttack`` set for a few seconds after the last
        damage, so the raw flag alone makes the next mob look engaged. This
        tracks the fight from the mob that attacked: it ends in the same tick
        when that mob leaves the feed, is dead, leaves the alert range, when
        the health stays normal for ``FIGHT_FULL_HEALTH_SECONDS``, or when the
        feed drops the flag. A latched flag does not start a later fight; only
        a new hit does.
        """
        self._remember_death_if_needed(snapshot)
        if not self._auto_move_enabled:
            self._clear_fight()
            self._fight_flag_latched = False
            self._fight_last_health = None
            return False
        local_player = snapshot.get("localPlayer") or {}
        now = time.monotonic()
        feed = defense_rules.combat_feed(snapshot)
        in_combat = defense_rules.feed_in_combat(feed)
        attackers = defense_rules.feed_attackers(feed)
        under_attack = bool(local_player.get("underAttack"))
        has_ages = defense_rules.feed_has_attacker_ages(feed)
        auto_defense = self._auto_defense_on()
        if auto_defense:
            near_hostiles = self._near_hostiles(snapshot)
            # A fresh hit from a close enemy starts defense. The hit id does not
            # have to match a marker, because the old target pick uses the
            # closest hostile when the id is unknown. A stale hit never does.
            hit = self._defense_fresh_hit(snapshot, feed, now) and bool(
                near_hostiles
            )
        else:
            hit = under_attack or bool(attackers)
        if (
            auto_defense
            and not getattr(self, "_defense_active", False)
            and not self._defense_at_gathering_node()
        ):
            # Auto defense starts only while gathering a node. A hit on the
            # road must not start a fight, pick a target, cast spells or
            # change the walk route; the walk keeps going.
            self._fight_flag_latched = False
            self._fight_last_health = _health_value(local_player)
            self._clear_fight()
            return False
        if not getattr(self, "_fight_active", False):
            if not hit:
                if not (
                    auto_defense
                    and in_combat is True
                    and self._near_hostiles(snapshot)
                    and not has_ages
                ):
                    self._fight_flag_latched = False
                    self._fight_last_health = None
                    return False
            elif under_attack and not attackers:
                if getattr(self, "_fight_flag_latched", False):
                    health = _health_value(local_player)
                    last = getattr(self, "_fight_last_health", None)
                    if health is None or last is None or health >= last:
                        # The same flag: the mob that caused it is gone.
                        return False
            self._begin_fight(snapshot)
            return True
        if self._fight_is_over(snapshot, now):
            if (
                auto_defense
                and in_combat is not False
                and self._defense_ready_to_target(snapshot)
                and (
                    not has_ages
                    or bool(self._defense_live_attackers(snapshot, feed, now))
                )
            ):
                # After a kill, go on with another hostile that is still here.
                target = self._choose_defense_target(snapshot, feed)
                current_id = getattr(self, "_fight_target_id", None)
                if target is not None and target.get("id") != current_id:
                    self._fight_target_id = target.get("id")
                    self._fight_target_kind = target.get("kind")
                    self._defense_target_id = target.get("id")
                    self._defense_target_kind = target.get("kind")
                    self._fight_flag_latched = False
                    self._fight_last_health = _health_value(local_player)
                    return True
            # The flag can stay set after the fight. Hold it latched until it
            # drops, so the next mob does not count as already engaged.
            self._fight_flag_latched = under_attack
            self._fight_last_health = _health_value(local_player)
            self._clear_fight()
            return False
        self._fight_last_health = _health_value(local_player)
        if auto_defense and self._defense_ready_to_target(snapshot):
            target = self._choose_defense_target(snapshot, feed, now)
            if target is not None:
                self._defense_target_id = target.get("id")
                self._defense_target_kind = target.get("kind")
        return True

    def _update_combat_pause(self, snapshot: dict[str, Any]) -> bool:
        """Stop pathing and gathering while the character is in combat.

        The game cancels a route and a harvest when a fight starts. The bot
        waits out the fight and then sends the same route again, or presses the
        gather button for the node it was gathering. The fight state is checked
        on every poll, so the pause ends in the same tick as the fight. This
        method returns True while the pause is active, so the caller can skip
        the path and gather steps.
        """
        in_fight = self._update_fight_state(snapshot)
        if not self._auto_move_enabled:
            self._combat_pause_active = False
            self._gather_resume_needed = False
            return False
        if in_fight == self._combat_pause_active:
            return in_fight

        if in_fight:
            self._combat_pause_active = True
            if self._auto_move_phase == "gathering":
                # The game drops the harvest, so press the gather button again
                # when the fight ends.
                self._gather_resume_needed = True
            # A standstill during the fight is not a blocked route.
            self._progress_target_id = None
            self._last_progress_position = None
            self._last_progress_at = None
            self.set_status("Combat: auto movement paused")
            return True

        # The fight is over: keep the route and the gather target.
        self._combat_pause_active = False
        now = time.monotonic()
        self._combat_ended_at = now
        if self._auto_move_phase == "gathering":
            # The fight cancels the harvest and takes time. Give the node a
            # fresh budget, so the bot finishes it before it picks the next
            # resource.
            self._gather_resume_needed = True
            self._gather_presses = 0
            self._gather_dry_presses = 0
            self._gather_corrections = 0
            self._gather_press_pending = False
            self._gather_started_at = None
            self._gather_last_progress_at = None
            self._gather_last_press_at = None
            self._gather_next_press_at = now - GATHER_CONFIRM_SECONDS
            target = self._gather_target
            if target is not None:
                self.set_status(
                    f"Combat ended; gathering {_resource_label(target)} again"
                )
            return False
        self.set_status("Combat ended; resuming travel")
        return False

    def _clear_defense_flags(self) -> None:
        """Drop the auto defense state without touching the fight state."""
        self._defense_active = False
        self._defense_retreating = False
        self._defense_node = None
        self._defense_target_id = None
        self._defense_target_kind = None
        self._defense_potion_at = None
        self._defense_status_text = None
        self._defense_dismounting = False
        self._defense_dismount_started_at = None
        self._defense_dismount_assumed = False
        self._defense_dismounted_by_defense = False
        self._defense_retreat_until = None
        self._defense_retreat_cooldown_until = None
        self._defense_retreat_kind = None
        self._defense_retreat_reason = ""
        self._defense_retreat_dirs = []

    def _defense_target_alive(
        self,
        snapshot: dict[str, Any],
        feed: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> bool:
        """Return True while the tracked defense target is alive and near."""
        if feed is None:
            feed = defense_rules.combat_feed(snapshot)
        if now is None:
            now = time.monotonic()
        dead = defense_rules.feed_dead_ids(feed)
        own_id = (snapshot.get("localPlayer") or {}).get("id")
        target_ids: list[Any] = []
        for name in ("_defense_target_id", "_fight_target_id"):
            value = getattr(self, name, None)
            if value is not None and value != own_id and value not in target_ids:
                target_ids.append(value)
        if not target_ids:
            return False
        if defense_rules.feed_has_attacker_ages(feed):
            if not self._defense_fresh_hit(snapshot, feed, now):
                return False
        alert_range = self._fight_alert_range()
        for bucket in ("mobs", "players"):
            for marker in snapshot.get(bucket) or []:
                if marker.get("id") not in target_ids or marker.get("id") in dead:
                    continue
                health = marker.get("health")
                if (
                    isinstance(health, (int, float))
                    and not isinstance(health, bool)
                    and float(health) <= 0.0
                ):
                    continue
                distance = _mob_distance(snapshot, marker)
                if distance is None or distance <= alert_range:
                    return True
        return False

    def _defense_can_finish(
        self,
        snapshot: dict[str, Any],
        feed: dict[str, Any],
        in_fight: bool,
        now: float | None = None,
    ) -> bool:
        """Return True only when the fight is over and no live attacker is near."""
        if in_fight:
            return False
        if now is None:
            now = time.monotonic()
        if getattr(self, "_defense_retreating", False):
            return False
        if defense_rules.feed_has_attacker_ages(feed):
            if self._defense_live_attackers(snapshot, feed, now):
                return False
            if self._defense_target_alive(snapshot, feed, now):
                return False
            return True
        if defense_rules.feed_in_combat(feed) is True:
            return False
        if self._defense_target_alive(snapshot, feed, now):
            return False
        if self._near_hostiles(snapshot):
            return False
        return True

    def _near_hostiles(self, snapshot: dict[str, Any]) -> list[dict[str, Any]]:
        """Return live mobs and players inside the alert range, with distance."""
        alert_range = self._fight_alert_range()
        dead = defense_rules.feed_dead_ids(defense_rules.combat_feed(snapshot))
        return [
            target
            for target in defense_rules.hostile_targets(snapshot)
            if target["distance"] <= alert_range and target["id"] not in dead
        ]

    def _choose_defense_target(
        self,
        snapshot: dict[str, Any],
        feed: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Return who hit you first, then the closest hostile mob or player."""
        if feed is None:
            feed = defense_rules.combat_feed(snapshot)
        if now is None:
            now = time.monotonic()
        near = self._near_hostiles(snapshot)
        if defense_rules.feed_has_attacker_ages(feed):
            # Prefer the marker of a recent attacker, but a recorded hit id may
            # not match a nearby marker. In that case fall back to the closest
            # live hostile, as the old defense target pick did.
            recent = self._defense_recent_attacker_ids(feed, now)
            matched = [target for target in near if target["id"] in recent]
            if matched:
                near = matched
        current_id = getattr(self, "_defense_target_id", None)
        for target in near:
            if target["id"] == current_id:
                return target
        attacker_ids: list[Any] = []
        for value in (
            getattr(self, "_fight_target_id", None),
            defense_rules.feed_last_attacker(feed),
            *defense_rules.feed_attackers(feed),
        ):
            if value is not None and value not in attacker_ids:
                attacker_ids.append(value)
        for candidate in attacker_ids:
            for target in near:
                if target["id"] == candidate:
                    return target
        if not near:
            return None
        return min(near, key=lambda target: target["distance"])

    def _health_percent(self, snapshot: dict[str, Any]) -> float | None:
        """Return the local health percent, or None when health is unknown."""
        local_player = snapshot.get("localPlayer") or {}
        health = _health_value(local_player)
        max_health = local_player.get("maxHealth")
        if (
            isinstance(max_health, bool)
            or not isinstance(max_health, (int, float))
            or float(max_health) <= 0.0
        ):
            own_id = local_player.get("id")
            max_health = None
            for player in snapshot.get("players") or []:
                if player.get("id") == own_id:
                    candidate = player.get("maxHealth", player.get("max_health"))
                    if (
                        isinstance(candidate, (int, float))
                        and not isinstance(candidate, bool)
                        and float(candidate) > 0.0
                    ):
                        max_health = candidate
                    break
        if (
            health is None
            or isinstance(max_health, bool)
            or not isinstance(max_health, (int, float))
            or float(max_health) <= 0.0
        ):
            return None
        return max(0.0, min(100.0, health / float(max_health) * 100.0))

    def _defense_at_gathering_node(self) -> bool:
        """Return True only after the gather key went out at the node."""
        if getattr(self, "_auto_move_phase", None) != "gathering":
            return False
        if getattr(self, "_gather_target", None) is None:
            return False
        if int(getattr(self, "_gather_presses", 0)) > 0:
            return True
        return getattr(self, "_gather_started_at", None) is not None

    def _defense_mounted_blocks(self, snapshot: dict[str, Any]) -> bool:
        """Return True while auto defense must not cast or press a potion."""
        if getattr(self, "_defense_dismounting", False):
            return True
        if getattr(self, "_defense_dismount_assumed", False):
            return False
        return _mounted_value(snapshot) is True

    def _defense_ready_to_target(self, snapshot: dict[str, Any]) -> bool:
        """Return True when defense may pick its target and start casting."""
        return not self._defense_mounted_blocks(snapshot)

    def _defense_hit_while_walking(self, snapshot: dict[str, Any]) -> bool:
        """Return True for a fresh attack while the bot is only walking.

        A stale ``inCombat`` flag or an old hit must not bypass the mount
        check after a fight.
        """
        if not self._auto_defense_on():
            return False
        if getattr(self, "_defense_active", False):
            return False
        if self._defense_at_gathering_node():
            return False
        if getattr(self, "_auto_move_phase", None) not in ("travel", "post_gather"):
            return False
        feed = defense_rules.combat_feed(snapshot)
        return self._defense_fresh_hit(snapshot, feed, time.monotonic())

    def _defense_in_combat(self, snapshot: dict[str, Any]) -> bool:
        """Return True while no remount may run."""
        if getattr(self, "_combat_pause_active", False):
            return True
        if getattr(self, "_defense_active", False):
            return True
        if self._auto_defense_on():
            feed = defense_rules.combat_feed(snapshot)
            if defense_rules.feed_in_combat(feed) is True:
                # A hit on the walk must not pause travel or the mount check.
                return self._defense_at_gathering_node()
        return False

    def _defense_status(self, text: str) -> None:
        """Set the defense status only when the text changes."""
        if getattr(self, "_defense_status_text", None) == text:
            return
        self._defense_status_text = text
        self.set_status(text)

    def _start_defense(self, snapshot: dict[str, Any], now: float) -> None:
        """Stop the harvest and route, remember the node, pick the attacker."""
        if not self._defense_at_gathering_node():
            return
        self._defense_active = True
        self._defense_retreating = False
        self._defense_retreat_until = None
        self._defense_retreat_cooldown_until = None
        self._defense_retreat_kind = None
        self._defense_retreat_reason = ""
        self._defense_retreat_dirs = []
        self._defense_dismounted_by_defense = False
        self._defense_potion_at = None
        self._defense_status_text = None
        target: dict[str, Any] | None = None
        if (
            getattr(self, "_auto_move_phase", None) == "gathering"
            and getattr(self, "_gather_target", None) is not None
        ):
            target = dict(self._gather_target)
        elif getattr(self, "_target_resource", None) is not None and (
            self._target_resource.get("kind") != "point"
        ):
            target = dict(self._target_resource)
        self._defense_node = target
        self._remember_danger_at_player(snapshot, target, now)
        if target is not None and target.get("id") is not None:
            node_id = target.get("id")
            self._selected_resource_id = node_id
            getattr(self, "_unreachable_ids", {}).pop(node_id, None)
            self._no_route_set().discard(node_id)
        gamepad = self._virtual_gamepad
        if gamepad is not None:
            try:
                gamepad.release()
            except (OSError, RuntimeError, tk.TclError):
                pass
        # Drop the walk route at once; the fight owns the character now.
        self._active_dirs = []
        self._active_speed = 1.0
        self._waypoints = []
        self._route_direct = False
        self._path_goal_grid = None
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._progress_target_id = None
        self._last_progress_position = None
        self._last_progress_at = None
        self._clear_prepath()
        if getattr(self, "_auto_move_phase", None) == "gathering":
            self._gather_target = target
            self._gather_resume_needed = True
            self._gather_presses = 0
            self._gather_dry_presses = 0
            self._gather_corrections = 0
            self._gather_press_pending = False
            self._gather_started_at = None
            self._gather_last_progress_at = None
            self._gather_last_press_at = None
            self._gather_next_press_at = now - GATHER_CONFIRM_SECONDS
            self._gather_nearby_amounts = {}
            self._gather_harvested_id = None
            self._gather_selected_started = False
            self._gather_wrong_retries = 0
            self._gather_wrong_next_at = None
            self._gather_check_logged = None
            self._clear_ability_node()
            self._auto_move_phase = "travel"
            self._target_resource = target
        elif target is not None:
            self._target_resource = target
        self._log("defense start", "attacked while gathering" if target else "attacked")
        if _mounted_value(snapshot) is True:
            # A mounted character cannot cast. Press the mount/dismount key
            # first and wait for the feed to show the character on foot.
            self._defense_dismounting = True
            self._defense_dismount_started_at = now
            self._defense_dismount_assumed = False
            self._defense_dismounted_by_defense = True
            self._defense_target_id = None
            self._defense_target_kind = None
            self._fight_target_id = None
            self._fight_target_kind = None
            if gamepad is not None:
                try:
                    gamepad.press_right_bumper()
                except (OSError, RuntimeError, ValueError, tk.TclError) as exc:
                    self._stop_auto_move(f"Auto defense stopped: {exc}")
                    return
            self._log("defense dismount", "mounted; pressing right bumper")
            self._defense_status("Auto defense: dismounting")
            return
        self._defense_dismounting = False
        self._defense_dismount_started_at = None
        self._defense_dismount_assumed = False
        feed = defense_rules.combat_feed(snapshot)
        chosen = self._choose_defense_target(snapshot, feed, now)
        self._defense_target_id = None if chosen is None else chosen.get("id")
        self._defense_target_kind = None if chosen is None else chosen.get("kind")
        if chosen is not None:
            self._fight_target_id = chosen.get("id")
            self._fight_target_kind = chosen.get("kind")
        if chosen is not None:
            self._defense_status(f"Auto defense: fighting {_mob_label(chosen) if chosen.get('kind') == 'mob' else _player_label(chosen)}")
        else:
            self._defense_status("Auto defense: no hostile in range")

    def _try_heal_potion(self, snapshot: dict[str, Any], now: float) -> bool:
        """Press the saved potion button once when health is low."""
        if self._defense_mounted_blocks(snapshot):
            return False
        button = self._heal_potion_button_value()
        if button == "off":
            return False
        health_pct = self._health_percent(snapshot)
        if health_pct is None or health_pct > DEFENSE_POTION_HEALTH_PERCENT:
            return False
        last = getattr(self, "_defense_potion_at", None)
        if last is not None and now - last < DEFENSE_POTION_COOLDOWN_SECONDS:
            return False
        if getattr(self, "_cast_spec", None) is not None or self._ability_holding(now):
            return False
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return False
        try:
            gamepad.release()
            tap = getattr(gamepad, "tap_button", None)
            if callable(tap):
                tap(button)
            else:
                gamepad.press_button(button)
                gamepad.release_button(button)
        except (OSError, RuntimeError, ValueError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto defense stopped: {exc}")
            return False
        self._defense_potion_at = now
        self._log("defense potion", button)
        return True

    def _update_defense_round(
        self, snapshot: dict[str, Any], feed: dict[str, Any], now: float
    ) -> None:
        """Run one defense tick: dismount wait, retreat rule, target, potion."""
        if getattr(self, "_defense_dismounting", False):
            mounted = _mounted_value(snapshot)
            started = getattr(self, "_defense_dismount_started_at", None)
            timed_out = (
                started is not None
                and now - started >= DEFENSE_DISMOUNT_TIMEOUT_SECONDS
            )
            if mounted is not False and not timed_out:
                self._active_dirs = []
                self._active_speed = 1.0
                self._defense_status("Auto defense: dismounting")
                return
            if timed_out and mounted is not False:
                # The feed never changed: carry on as if the press worked.
                self._defense_dismount_assumed = True
                self._log("defense dismount timeout", "continuing")
            else:
                self._defense_dismount_assumed = False
            self._defense_dismounting = False
            self._defense_dismount_started_at = None
        if self._defense_mounted_blocks(snapshot):
            self._active_dirs = []
            self._active_speed = 1.0
            self._defense_status("Auto defense: dismounting")
            return
        near = self._near_hostiles(snapshot)
        # The retreat rule counts only real, recent attackers, never old hits
        # or idle mobs that stand nearby.
        attackers = self._defense_live_attackers(snapshot, feed, now, near=near)
        health_pct = self._health_percent(snapshot)
        threshold = self._retreat_health_percent_value()
        low_health = health_pct is not None and health_pct < float(threshold)
        multi_reason = ""
        if len(attackers) >= DEFENSE_MULTI_ATTACKERS:
            multi_reason = f"{len(attackers)} attackers"
        enemies_present = bool(near)
        was_retreating = bool(getattr(self, "_defense_retreating", False))
        hold_until = getattr(self, "_defense_retreat_until", None)
        cooldown_until = getattr(self, "_defense_retreat_cooldown_until", None)
        retreat_reason = ""
        new_kind = getattr(self, "_defense_retreat_kind", None)
        if was_retreating:
            # Stay in retreat until the reason clears or the enemies are gone.
            if not enemies_present:
                retreat_reason = ""
            elif low_health:
                retreat_reason = f"low health {health_pct:.0f}%"
                new_kind = "low_health"
            elif multi_reason:
                retreat_reason = multi_reason
                new_kind = "multi"
            elif hold_until is not None and now < hold_until:
                retreat_reason = getattr(self, "_defense_retreat_reason", "") or "retreat"
            else:
                retreat_reason = ""
        elif cooldown_until is None or now >= cooldown_until:
            if low_health:
                retreat_reason = f"low health {health_pct:.0f}%"
                new_kind = "low_health"
            elif multi_reason:
                retreat_reason = multi_reason
                new_kind = "multi"
        if retreat_reason:
            if not was_retreating:
                self._log("defense retreat", retreat_reason)
                self._defense_status_text = None
                self._defense_retreat_until = now + DEFENSE_RETREAT_HOLD_SECONDS
                threats = attackers or near
                self._defense_retreat_dirs = defense_rules.retreat_directions(
                    snapshot, threats
                )
            else:
                # Keep one direction for the whole retreat so the stick does
                # not swing left and right between ticks.
                if not getattr(self, "_defense_retreat_dirs", None):
                    threats = attackers or near
                    self._defense_retreat_dirs = defense_rules.retreat_directions(
                        snapshot, threats
                    )
            self._defense_retreat_kind = new_kind
            self._defense_retreat_reason = retreat_reason
            self._defense_retreating = True
            self._active_dirs = list(getattr(self, "_defense_retreat_dirs", None) or [])
            self._active_speed = 1.0
            self._defense_status(
                f"Auto defense: retreating ({self._defense_retreat_reason})"
            )
            self._try_heal_potion(snapshot, now)
            return
        if was_retreating:
            self._defense_retreat_cooldown_until = (
                now + DEFENSE_RETREAT_COOLDOWN_SECONDS
            )
            self._defense_retreat_until = None
            self._defense_retreat_kind = None
            self._defense_retreat_reason = ""
            self._defense_retreat_dirs = []
        self._defense_retreating = False
        self._active_dirs = []
        self._active_speed = 1.0
        target = self._choose_defense_target(snapshot, feed, now)
        self._defense_target_id = None if target is None else target.get("id")
        self._defense_target_kind = None if target is None else target.get("kind")
        if target is not None:
            self._fight_target_id = target.get("id")
            self._fight_target_kind = target.get("kind")
            label = (
                _mob_label(target)
                if target.get("kind") == "mob"
                else _player_label(target)
            )
            self._defense_status(f"Auto defense: fighting {label}")
        else:
            self._defense_status("Auto defense: no hostile in range")
        self._try_heal_potion(snapshot, now)

    def _update_auto_defense(self, snapshot: dict[str, Any]) -> bool:
        """Run the auto defense rule on every poll, or nothing when it is off."""
        if not self._auto_defense_on() or not self._auto_move_enabled:
            if getattr(self, "_defense_active", False):
                self._clear_defense_flags()
            return False
        now = time.monotonic()
        feed = defense_rules.combat_feed(snapshot)
        cancelled_at = defense_rules.feed_harvest_cancel_ms(feed)
        if cancelled_at is not None and cancelled_at != getattr(
            self, "_defense_last_harvest_cancel_ms", None
        ):
            self._defense_last_harvest_cancel_ms = cancelled_at
            if getattr(self, "_auto_move_phase", None) == "gathering":
                # HarvestCancel (event 60): stop harvesting and drop the route.
                self._gather_resume_needed = True
                self._active_dirs = []
                self._waypoints = []
                self._route_direct = False
                self._path_goal_grid = None
                self._path_arrived = False
                self._final_approach_active = False
                gamepad = self._virtual_gamepad
                if gamepad is not None:
                    try:
                        gamepad.release()
                    except (OSError, RuntimeError, tk.TclError):
                        pass
                self._log("harvest cancel", "event 60")
        in_fight = bool(
            getattr(self, "_combat_pause_active", False)
            or getattr(self, "_fight_active", False)
        )
        if not getattr(self, "_defense_active", False):
            if not in_fight:
                return False
            if not self._defense_at_gathering_node():
                return False
            self._start_defense(snapshot, now)
        if not in_fight:
            if not self._defense_can_finish(snapshot, feed, in_fight, now):
                # The target is alive or a hostile is near: keep the fight
                # state and do not start the walk back to the node.
                self._update_defense_round(snapshot, feed, now)
                return True
            self._finish_defense(snapshot)
            return False
        self._update_defense_round(snapshot, feed, now)
        return True

    def _finish_defense(self, snapshot: dict[str, Any]) -> None:
        """End the defense and set the way back to the saved node."""
        node = getattr(self, "_defense_node", None)
        self._release_cast()
        self._clear_defense_flags()
        self._clear_fight()
        self._active_dirs = []
        self._active_speed = 1.0
        live: dict[str, Any] | None = None
        if node is not None and node.get("id") is not None:
            # The node was already gathered: finish it even when its charges
            # fell below the pick limit during the gather or the fight.
            live = self._allowed_node_by_id(
                snapshot,
                node.get("id"),
                apply_min_amount=False,
                skip_empty=True,
            )
        if live is not None:
            node_id = live.get("id")
            getattr(self, "_unreachable_ids", {}).pop(node_id, None)
            self._no_route_set().discard(node_id)
            self._defense_resume_node_id = node_id
            self._target_resource = live
            self._selected_resource_id = node_id
            self._waypoints = []
            self._route_direct = False
            self._path_goal_grid = None
            self._path_arrived = False
            self._path_unreachable = False
            self._final_approach_active = False
            self._approach_started_at = None
            self._clear_prepath()
            self._auto_move_phase = "travel"
            self._gather_target = None
            self.set_status(f"Defense done; returning to {_resource_label(live)}")
            self._log("defense end", f"returning to {_resource_label(live)}")
        else:
            self._defense_resume_node_id = None
            self._auto_move_phase = "travel"
            self.set_status("Defense done; resuming travel")
            self._log("defense end", "resuming travel")
        self._mark_dirty()

    def _resume_defense_node(
        self, snapshot: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Return the node saved by auto defense while it is still live."""
        node_id = getattr(self, "_defense_resume_node_id", None)
        if node_id is None:
            return None
        now = time.monotonic()
        unreachable_at = getattr(self, "_unreachable_ids", {}).get(node_id)
        if node_id in self._no_route_set() or (
            unreachable_at is not None
            and now - unreachable_at < UNREACHABLE_RETRY_SECONDS
        ):
            # The saved node was skipped: do not retry it every tick.
            self._defense_resume_node_id = None
            return None
        live = self._allowed_node_by_id(
            snapshot,
            node_id,
            apply_min_amount=False,
            skip_empty=True,
        )
        if live is not None:
            return live
        self._defense_resume_node_id = None
        return None

    def _update_mount(self, snapshot: dict[str, Any]) -> bool:
        """Bring the character back to its mount after a combat dismount.

        The game dismounts the character when a fight starts. This records the
        spot, walks back when the fight ends, presses the interact key, and
        resumes the route after the mount flag returns. A lost mount gives up
        after ``MOUNT_MAX_TRIES`` and carries on on foot. Returns True while
        the return owns the movement, so the route does not run on foot.
        """
        local_player = snapshot.get("localPlayer") or {}
        if "x" not in local_player or "y" not in local_player:
            return False
        mounted = _mounted_value(snapshot)
        if not self._auto_move_enabled:
            if self._mount_returning:
                self._clear_mount_return()
            self._last_mounted = mounted
            self._mount_lost = False
            return False
        if self._defense_hit_while_walking(snapshot):
            # A hit on the walk changes nothing: keep the route moving and do
            # not start the return-to-mount walk.
            if mounted is not None:
                self._last_mounted = mounted
            return False
        if getattr(self, "_defense_active", False):
            # Auto defense owns movement until it ends. Record the dismount
            # spot, but do not walk back to the mount or clear retreat input.
            if mounted is not None:
                previous = self._last_mounted
                self._last_mounted = mounted
                if (
                    mounted is False
                    and previous is True
                    and not self._mount_returning
                ) or (
                    mounted is False
                    and not self._mount_returning
                    and getattr(self, "_defense_dismounted_by_defense", False)
                ):
                    self._mount_lost = True
                    self._mount_lost_position = (
                        float(local_player.get("x", 0.0)),
                        float(local_player.get("y", 0.0)),
                    )
                    self._mount_return_waypoints = []
                    self._mount_return_started_at = None
                    self._mount_attempts = 0
                    self._mount_press_at = None
                    self._mount_returning = True
                    self._path_arrived = False
                    self._path_unreachable = False
            return False
        if mounted is None:
            # No mount flag: hold the route while the return path waits for
            # the mount, and never read the missing flag as mounted.
            if self._mount_returning:
                self._active_dirs = []
                self._active_speed = 1.0
                return True
            return False

        previous = self._last_mounted
        self._last_mounted = mounted
        lpx = float(local_player.get("x", 0.0))
        lpy = float(local_player.get("y", 0.0))
        now = time.monotonic()

        if mounted:
            # The character is on the mount. The node state stays, because a
            # character that gathers keeps its mount: the LT press is the
            # dismount, so it must still run when the feed says mounted.
            self._mount_lost = False
            if self._mount_returning:
                self._clear_mount_return()
                self._finish_mount_return()
                self.set_status("Mounted; resuming the route")
            return False

        if (
            previous is True
            and not self._mount_returning
            and (
                self._combat_pause_active
                or self._defense_in_combat(snapshot)
                or bool(local_player.get("underAttack"))
                or (
                    self._combat_ended_at is not None
                    and now - self._combat_ended_at <= MOUNT_LOSS_GRACE_SECONDS
                )
            )
        ):
            # The fight took the mount: remember where the mount stayed.
            self._mount_lost = True
            self._mount_lost_position = (lpx, lpy)
            self._mount_return_waypoints = []
            self._mount_return_started_at = None
            self._mount_attempts = 0
            self._mount_press_at = None
            self._mount_returning = True
            self._active_dirs = []
            self._active_speed = 1.0
            # The old route is done; the return walk sets its own directions.
            self._path_arrived = False
            self._path_unreachable = False
            self.set_status("Dismounted by combat; returning to mount")
            return True

        if not self._mount_returning:
            return False

        if self._combat_pause_active or self._defense_in_combat(snapshot):
            # Do not remount while the character is still in combat.
            self._active_dirs = []
            self._active_speed = 1.0
            return True

        if self._mount_return_started_at is None:
            self._mount_return_started_at = now
        return self._return_to_mount(lpx, lpy, now, snapshot)

    def _return_to_mount(
        self,
        lpx: float,
        lpy: float,
        now: float,
        snapshot: dict[str, Any] | None = None,
    ) -> bool:
        """Walk back to the dismount spot and press the interact key."""
        spot = self._mount_lost_position
        if spot is None:
            return False
        reach = MOUNT_REACH_CELLS * self._cell_size()
        distance = math.hypot(spot[0] - lpx, spot[1] - lpy)
        started_at = self._mount_return_started_at
        if (
            distance > reach
            and started_at is not None
            and now - started_at >= MOUNT_RETURN_TIMEOUT_SECONDS
        ):
            self._clear_mount_return()
            self._finish_mount_return()
            self.set_status(
                "Could not walk back to the mount spot; carrying on on foot"
            )
            return False

        if distance > reach:
            self._build_mount_return_path(lpx, lpy, spot, snapshot)
            cell_size = self._cell_size()
            dirs, remaining, arrived, speed = compute_movement_step(
                (lpx, lpy),
                self._mount_return_waypoints,
                waypoint_radius=WAYPOINT_RADIUS_CELLS * cell_size,
                final_radius=reach,
                final_slow_radius=SLOW_RADIUS_CELLS * cell_size,
                min_speed=MIN_APPROACH_SPEED,
            )
            self._mount_return_waypoints = remaining
            self._active_dirs = dirs
            self._active_speed = 0.0 if arrived else speed
            self.set_status("Dismounted by combat; returning to mount")
            return True

        # At the spot. Release the stick before the interact press.
        self._mount_return_waypoints = []
        self._active_dirs = []
        self._active_speed = 1.0
        if self._mount_press_at is not None and now < self._mount_press_at:
            return True
        if self._mount_attempts >= MOUNT_MAX_TRIES:
            self._clear_mount_return()
            self._finish_mount_return()
            self.set_status(
                f"Could not mount at the dismount spot after "
                f"{MOUNT_MAX_TRIES} tries; carrying on on foot"
            )
            return False
        gamepad = self._virtual_gamepad
        if gamepad is None:
            self._clear_mount_return()
            self._finish_mount_return()
            return False
        try:
            gamepad.release()
            gamepad.press_right_bumper()
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto movement stopped: {exc}")
            return False
        self._mount_attempts += 1
        self._mount_press_at = now + MOUNT_WAIT_SECONDS
        self.set_status(
            f"Mounting at the dismount spot "
            f"(try {self._mount_attempts}/{MOUNT_MAX_TRIES})"
        )
        return True

    def _build_mount_return_path(
        self,
        lpx: float,
        lpy: float,
        spot: tuple[float, float],
        snapshot: dict[str, Any] | None = None,
    ) -> None:
        """Fill the return waypoints once, from the current spot to the mount."""
        if self._mount_return_waypoints:
            return
        self._ensure_walkable_grid()
        if (
            self._walkable_grid is None
            or self._grid_width <= 0
            or self._grid_height <= 0
        ):
            self._mount_return_waypoints = [spot]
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
        goal_grid = world_to_grid(
            spot[0],
            spot[1],
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=self._grid_width,
            grid_height=self._grid_height,
        )
        cells = (
            None
            if self._mask_is_missing()
            else self._route_cells(
                start_grid,
                goal_grid,
                penalties=self._mob_penalty_cells(snapshot or {}),
            )
        )
        if not cells:
            self._mount_return_waypoints = [spot]
            return
        waypoints = [
            grid_to_world(
                gx,
                gy,
                center_x=bounds.center_x,
                center_y=bounds.center_y,
                extent=bounds.extent,
                grid_width=self._grid_width,
                grid_height=self._grid_height,
            )
            for gx, gy in cells
        ]
        waypoints.append(spot)
        self._mount_return_waypoints = waypoints

    def _clear_mount_return(self) -> None:
        """Forget the dismount spot and the mount tries."""
        self._mount_lost_position = None
        self._mount_return_waypoints = []
        self._mount_returning = False
        self._mount_attempts = 0
        self._mount_press_at = None
        self._mount_return_started_at = None
        # The return path owned the mount, so it also drops its own walk wait.
        # A later ``Require mount to walk`` check must not read a flag that the
        # return path left behind.
        self._mount_gate_reset()

    def _finish_mount_return(self) -> None:
        """Drop the old route so travel or gather starts again from here."""
        self._path_goal_grid = None
        self._waypoints = []
        self._route_direct = False
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._active_dirs = []
        self._active_speed = 1.0
        self._progress_target_id = None
        self._last_progress_position = None
        self._last_progress_at = None

    def _mount_gate_reset(self) -> None:
        """Forget a finished mount wait, so the next walk starts at once."""
        if not getattr(self, "_walk_mount_ok", True):
            # The mount arrived: step the route again on the next tick.
            self._dirty = True
        self._walk_mount_ok = True
        self._walk_mount_presses = 0
        self._walk_mount_press_at = None

    def _ensure_mounted_for_walk(self, snapshot: dict[str, Any]) -> bool:
        """Make sure the character is mounted before a walk starts or continues.

        This is the one check in front of every walk: a new walk after arrival,
        a gather end, a stop and restart, a fight that ends, a map change, a
        clicked point, and a walk that is already running when the feed says the
        character is on foot.

        A mounted character walks as before, with no extra delay. An unmounted
        one gets no stick input: the stick is released, the mount key (right
        bumper) is pressed with the same press timing as the return path, and
        the walk waits for ``mounted`` in the feed for
        ``MOUNT_WALK_WAIT_SECONDS``. After ``MOUNT_WALK_PRESS_TRIES`` it shows
        ``Not mounted; waiting`` and keeps retrying, so the character never
        walks on foot.

        While the return-to-dismount path runs, that path owns the mount, so
        this check only waits and does not press the bumper again.
        """
        variable = getattr(self, "_require_mount_to_walk", None)
        if variable is not None and not bool(variable.get()):
            # The setting is off: the old behaviour comes back.
            self._mount_gate_reset()
            return True
        if not self._auto_move_enabled:
            self._mount_gate_reset()
            return True
        if self._defense_in_combat(snapshot):
            # No mount key while the character is still in combat.
            self._walk_mount_ok = False
            self._active_dirs = []
            self._active_speed = 1.0
            return False
        if getattr(self, "_mount_returning", False):
            # The return-to-dismount path owns the mount. Hold the stick and
            # wait for it; this check must not press the bumper again.
            self._walk_mount_ok = False
            self._active_dirs = []
            self._active_speed = 1.0
            return False
        mounted = _mounted_value(snapshot)
        if mounted is None and getattr(self, "_mount_lost", False):
            # The mount was lost and the feed has no flag now: wait for it
            # instead of walking on foot.
            mounted = False
        if mounted is not False:
            # Mounted, or the feed has no mount flag and no mount was lost:
            # walk as before.
            self._mount_lost = False
            self._mount_gate_reset()
            return True

        # On foot. Hold the stick first, so the character never walks on foot.
        self._walk_mount_ok = False
        self._active_dirs = []
        self._active_speed = 1.0
        now = time.monotonic()
        press_at = getattr(self, "_walk_mount_press_at", None)
        if press_at is not None and now < press_at:
            return False
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return False
        try:
            gamepad.release()
            gamepad.press_right_bumper()
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto movement stopped: {exc}")
            return False
        presses = int(getattr(self, "_walk_mount_presses", 0)) + 1
        self._walk_mount_presses = presses
        self._walk_mount_press_at = now + MOUNT_WALK_WAIT_SECONDS
        if presses <= MOUNT_WALK_PRESS_TRIES:
            self.set_status(
                f"Mounting before walk "
                f"(try {presses}/{MOUNT_WALK_PRESS_TRIES})"
            )
        else:
            self.set_status("Not mounted; waiting")
        return False

    def _begin_ability_node(self, target: dict[str, Any]) -> None:
        """Start the dismount ability for one node.

        The arrival at the node is the dismount, so the dismount cooldown starts
        here. The attack note starts clear: a node with no attack gets no press.
        """
        self._ability_node_id = target.get("id")
        self._ability_attacked = False
        self._ability_pressed = False
        self._ability_ready_at = time.monotonic() + self._dismount_cooldown_value()
        self._ability_hold_until = None

    def _clear_ability_node(self) -> None:
        """Drop the press of the node, so no late press follows it."""
        self._ability_node_id = None
        self._ability_attacked = False
        self._ability_pressed = False
        self._ability_ready_at = None
        self._ability_hold_until = None

    def _ability_holding(self, now: float | None = None) -> bool:
        """Return True while the LT press still holds back every other key."""
        hold_until = getattr(self, "_ability_hold_until", None)
        if hold_until is None:
            return False
        if now is None:
            now = time.monotonic()
        if now >= hold_until:
            self._ability_hold_until = None
            return False
        return True

    def _log_ability(self, reason: str, *, pressed: bool = False) -> None:
        """Write one LT line, but only during a fight or when a press is due.

        A node far from every fight would otherwise write a skip line on every
        poll. The line is also kept to one per reason: the cooldown of the same
        attack counts down for several seconds, and the same skip need not
        repeat for each tick.
        """
        if not (
            pressed
            or getattr(self, "_ability_attacked", False)
            or getattr(self, "_fight_active", False)
        ):
            return
        kind = " ".join(reason.split()[:2])
        if not pressed and kind == getattr(self, "_ability_skip_logged", None):
            return
        self._ability_skip_logged = None if pressed else kind
        if pressed:
            self._log("LT press", reason)
        else:
            self._log("LT skip", reason)

    def _ability_mount_text(self, snapshot: dict[str, Any]) -> str:
        """Return the mount flag of the feed as short log text."""
        mounted = _mounted_value(snapshot)
        return "unknown" if mounted is None else str(mounted)

    def _update_dismount_ability(self, snapshot: dict[str, Any]) -> bool:
        """Press LT once at a node where the character is attacked.

        The press belongs to the node: it needs the combat state that the bot
        tracks itself, the dismount cooldown, and the ability cooldown when that
        is above 0. One press per node. After the press, every other key waits
        for ``ABILITY_PRESS_HOLD_SECONDS``. The mount flag does not gate the press:
        a character keeps its mount while it gathers, and the LT press is the
        dismount, so a feed that still says ``mounted`` is the normal case. Each
        attempt and each skip writes one line to the run log. Returns True when
        the press ran in this tick, so the caller sends no walk or gather key.
        """
        if not self._dismount_ability_on():
            self._log_ability("switch off")
            return False
        if not self._auto_move_enabled or self._auto_move_phase != "gathering":
            # The node is over, so its press is over too.
            self._clear_ability_node()
            self._log_ability(f"not gathering (phase {self._auto_move_phase})")
            return False
        current = self._gather_target or {}
        node_id = current.get("id")
        if node_id is None or node_id != getattr(self, "_ability_node_id", None):
            self._log_ability(f"no node press (node {node_id})")
            return False
        mounted_text = self._ability_mount_text(snapshot)
        if getattr(self, "_mount_returning", False):
            self._log_ability(f"returning to mount (mounted={mounted_text})")
            return False
        if getattr(self, "_fight_active", False):
            self._ability_attacked = True
        if not self._ability_attacked:
            # No tracked fight and no press due: nothing to write.
            return False
        if self._ability_pressed:
            self._log_ability(f"already pressed (mounted={mounted_text})")
            return False
        now = time.monotonic()
        ready_at = getattr(self, "_ability_ready_at", None)
        if ready_at is not None and now < ready_at:
            self._log_ability(
                f"dismount cooldown {ready_at - now:.1f} s (mounted={mounted_text})"
            )
            return False
        cooldown = self._ability_cooldown_value()
        last_press = getattr(self, "_ability_last_press_at", None)
        if cooldown > 0.0 and last_press is not None and now - last_press < cooldown:
            self._log_ability(
                f"ability cooldown {cooldown - (now - last_press):.1f} s "
                f"(mounted={mounted_text})"
            )
            return False
        gamepad = self._virtual_gamepad
        if gamepad is None:
            self._log_ability(f"no gamepad (mounted={mounted_text})")
            return False
        try:
            gamepad.release()
            gamepad.press_left_trigger()
        except (OSError, RuntimeError, ValueError) as exc:
            self._stop_auto_move(f"Dismount ability stopped: {exc}")
            return False
        self._ability_pressed = True
        self._ability_last_press_at = now
        self._ability_hold_until = now + ABILITY_PRESS_HOLD_SECONDS
        self._log_ability(f"node {node_id}, mounted={mounted_text}", pressed=True)
        self.set_status("Under attack; pressing LT")
        return True

    def _check_under_attack_after_arrival(self, snapshot: dict[str, Any]) -> None:
        local_player = snapshot.get("localPlayer") or {}
        under_attack = bool(local_player.get("underAttack"))
        if under_attack and not self._under_attack_alert_active:
            self._ring_bell()
        self._under_attack_alert_active = under_attack

    def _point_target(self) -> dict[str, Any] | None:
        """Return the clicked point as a target, or None for a node route."""
        if self._walk_point is None:
            return None
        return {
            "id": None,
            "kind": "point",
            "x": self._walk_point[0],
            "y": self._walk_point[1],
        }

    def _on_target_arrived(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> None:
        """Gather a node, or stop at a clicked point."""
        if target.get("kind") == "point":
            self._finish_walk_point(target)
            return
        self._begin_gathering(snapshot, target)

    def _finish_walk_point(self, target: dict[str, Any]) -> None:
        """Stop at the clicked point and pick no next node."""
        self._log("walk point reached", _resource_label(target))
        self._stop_auto_move("Reached point", error=False)

    def _begin_gathering(self, snapshot: dict[str, Any], target: dict[str, Any]) -> None:
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return
        amount = _node_amount(snapshot, target)
        if amount is not None and amount <= 0:
            self._skip_empty_target(target)
            return
        try:
            gamepad.release()
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto gathering stopped: {exc}")
            return
        self._gather_target = dict(target)
        self._defense_resume_node_id = None
        self._gather_cluster_ids = self._gather_cluster_ids_for(snapshot, target)
        memory = self._memory()
        now = time.monotonic()
        memory.remember_node(target.get("id"), now)
        memory.remember_nodes(self._gather_cluster_ids, now)
        self._gather_vicinity_ids = self._gather_nearby_ids_for(snapshot, target)
        self._gather_presses = 0
        self._gather_corrections = 0
        self._gather_press_pending = False
        self._gather_dry_presses = 0
        self._gather_started_at = None
        self._gather_amount = amount
        self._gather_last_progress_at = None
        self._gather_next_press_at = None
        self._gather_resume_needed = False
        self._gather_inventory = _inventory_amounts(snapshot)
        self._gather_last_item_at = None
        self._gather_last_press_at = None
        self._gather_nearby_amounts = self._gather_vicinity_amounts(snapshot, target)
        self._gather_harvested_id = None
        self._gather_selected_started = False
        self._gather_wrong_retries = 0
        self._gather_wrong_next_at = None
        self._gather_check_logged = None
        self._clear_prepath()
        self._begin_ability_node(target)
        self._auto_move_phase = "gathering"
        self._log("gather start", _resource_label(target))
        self.set_status(f"Gathering {_resource_label(target)}")
        self._schedule_after(
            int(ARRIVAL_PRESS_DELAY_SECONDS * 1000),
            lambda: self._press_gather_after_arrival(target),
        )

    def _schedule_after(self, delay_ms: int, callback: Callable[[], None]) -> None:
        """Run ``callback`` later on the UI thread, or at once without a Tk root."""
        after = getattr(self._root, "after", None)
        if callable(after):
            after(delay_ms, callback)
        else:
            callback()

    def _press_gather_after_arrival(self, target: dict[str, Any]) -> None:
        """Press the gather button a moment after the character arrives.

        The press is skipped when the fresh position is outside the reach of
        the node. The gather step then walks the character in and presses.
        """
        if not self._auto_move_enabled or self._auto_move_phase != "gathering":
            return
        if getattr(self, "_combat_pause_active", False) or self._ability_holding():
            # The fight canceled the harvest, or the LT press still waits. The
            # next gather step sends the gather key again.
            return
        current = self._gather_target
        if current is None or current.get("id") != target.get("id"):
            return
        snapshot = getattr(self, "_latest_snapshot", None) or {}
        if not self._send_gather_press(snapshot, target):
            if self._auto_move_enabled and self._auto_move_phase == "gathering":
                self._gather_press_pending = True
            return

    def _gather_cluster(
        self,
        snapshot: dict[str, Any],
        target: dict[str, Any],
        radius: float = GATHER_CLUSTER_RADIUS,
    ) -> list[dict[str, Any]]:
        """Return every resource within ``radius`` of ``target``."""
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
            <= radius
        ]

    def _gather_cluster_ids_for(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> set[Any]:
        return {
            resource.get("id")
            for resource in self._gather_cluster(snapshot, target)
            if resource.get("id") is not None
        }

    def _gather_nearby_ids_for(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> set[Any]:
        """Return the ids of the nodes that sit around ``target``.

        The game can pick one of these nodes instead of the target when the
        gather button is pressed.
        """
        return {
            resource.get("id")
            for resource in self._gather_cluster(
                snapshot, target, radius=GATHER_VICINITY_RADIUS
            )
            if resource.get("id") is not None
        }

    def _gather_vicinity_amounts(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> dict[Any, int | None]:
        """Return the charges of each node near the target or the player.

        The feed has no harvest-start id. The bot reads the harvested node
        from the charge change or the loss of these nodes.
        """
        target_id = target.get("id")
        target_x = float(target.get("x", 0.0))
        target_y = float(target.get("y", 0.0))
        local_player = snapshot.get("localPlayer") or {}
        has_player = "x" in local_player and "y" in local_player
        px = float(local_player.get("x", 0.0)) if has_player else None
        py = float(local_player.get("y", 0.0)) if has_player else None
        reach = self._gather_reach()
        amounts: dict[Any, int | None] = {}
        for resource in snapshot.get("resources") or []:
            node_id = resource.get("id")
            if node_id is None or node_id == target_id:
                continue
            try:
                x = float(resource.get("x", 0.0))
                y = float(resource.get("y", 0.0))
            except (TypeError, ValueError):
                continue
            near_target = (
                math.hypot(x - target_x, y - target_y) <= GATHER_VICINITY_RADIUS
            )
            near_player = (
                px is not None
                and py is not None
                and math.hypot(x - px, y - py) <= reach
            )
            if not (near_target or near_player):
                continue
            amounts[node_id] = _node_amount(snapshot, resource)
        return amounts

    def _harvest_added_item(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> bool:
        """Return True when the inventory gained a resource of the target type.

        One press harvests the whole node, and its items arrive during the
        harvest. This marks the last time an item arrived, so the caller knows
        that the harvest is still running.
        """
        resource_type = target.get("type")
        before = self._gather_inventory
        amounts = _inventory_amounts(snapshot)
        self._gather_inventory = amounts
        if resource_type is None:
            return False
        entries = {
            int(entry.get("itemId", 0)): entry for entry in snapshot.get("inventory") or []
        }
        for item_id, amount in amounts.items():
            if amount <= before.get(item_id, 0):
                continue
            entry = entries.get(item_id) or {"itemId": item_id}
            label = _inventory_label(entry, getattr(self, "_item_names", {}) or {})
            if _item_resource_type(label) == resource_type:
                return True
        return False

    def _cell_size(self) -> float:
        """Return the world size of one route cell.

        Movement radii use a fixed world scale, so a finer route grid does not
        shrink the arrival radius or the gather reach.
        """
        bounds = self._map_alignment.active_bounds
        grid_step = max(1, int(getattr(self, "_grid_step", 4)))
        scale = 4.0 / grid_step
        return (
            max(float(bounds.extent) / max(float(self._grid_width), 1.0), 1e-6)
            * scale
        )

    def _gather_reach(self) -> float:
        """Return the distance, in world units, at which the gather button works."""
        return GATHER_REACH_CELLS * self._cell_size()

    def _distance_to_target(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> float | None:
        """Return the distance from the player to ``target``, or None if unknown."""
        local_player = snapshot.get("localPlayer") or {}
        if "x" not in local_player or "y" not in local_player:
            return None
        return math.hypot(
            float(target.get("x", 0.0)) - float(local_player.get("x", 0.0)),
            float(target.get("y", 0.0)) - float(local_player.get("y", 0.0)),
        )

    def _direction_to_target(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> list[str]:
        """Return the stick directions that move the player toward ``target``."""
        local_player = snapshot.get("localPlayer") or {}
        dx = float(target.get("x", 0.0)) - float(local_player.get("x", 0.0))
        dy = float(target.get("y", 0.0)) - float(local_player.get("y", 0.0))
        dirs: list[str] = []
        if abs(dx) > 0.05:
            dirs.append("right" if dx > 0.0 else "left")
        if abs(dy) > 0.05:
            dirs.append("down" if dy > 0.0 else "up")
        return dirs

    def _press_gather_now(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> bool:
        """Press the gather key, but only when the node is inside its reach."""
        distance = self._distance_to_target(snapshot, target)
        if distance is not None and distance > self._gather_reach():
            self.set_status(
                f"Too far from {_resource_label(target)}: {distance:.1f} "
                f"(gather reach {self._gather_reach():.1f}); moving closer"
            )
            return False
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return False
        try:
            gamepad.release()
            self._check_under_attack_after_arrival(snapshot)
            gamepad.press_right_bumper()
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto gathering stopped: {exc}")
            return False
        self._gather_last_press_at = time.monotonic()
        return True

    def _correct_toward_target(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> bool:
        """Walk one short step toward the node; never press the gather key.

        The walk can stop outside the reach of the node when the last path cell
        sits near it, or when the server position lags behind. Short steps close
        the gap. The gather key is sent only when a later snapshot shows the
        character inside the reach, so a press cannot miss. After
        ``GATHER_CORRECTION_TRIES`` steps the node is dropped.
        """
        distance = self._distance_to_target(snapshot, target)
        if distance is None:
            return False
        if self._gather_corrections >= GATHER_CORRECTION_TRIES:
            self._skip_unreachable_target(target)
            return False
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return False
        dirs = self._direction_to_target(snapshot, target)
        if not dirs:
            # On the node position and still out of reach: a press cannot help.
            self._skip_unreachable_target(target)
            return False
        try:
            gamepad.set_directions(dirs, speed=GATHER_CORRECTION_SPEED)
            time.sleep(GATHER_CORRECTION_SECONDS)
            gamepad.release()
        except (OSError, RuntimeError, tk.TclError) as exc:
            self._stop_auto_move(f"Auto gathering stopped: {exc}")
            return False
        self._gather_corrections += 1
        # Give the game time to send the new position before the next press.
        self._gather_next_press_at = time.monotonic() + GATHER_SETTLE_SECONDS
        if self._gather_presses < GATHER_MAX_PRESSES:
            self._gather_press_pending = True
        self.set_status(
            f"Too far from {_resource_label(target)}: {distance:.1f} "
            f"(gather reach {self._gather_reach():.1f}); moving closer"
        )
        return True

    def _live_target(
        self, snapshot: dict[str, Any], target: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Return the target node from the live feed, or None when it is gone."""
        target_id = target.get("id")
        for resource in snapshot.get("resources") or []:
            if resource.get("id") == target_id:
                return resource
        return None

    def _send_gather_again(
        self,
        snapshot: dict[str, Any],
        target: dict[str, Any],
        lost_nearby: set[Any],
        *,
        reason: str = "",
        dry: bool = True,
    ) -> bool:
        """Press the target gather key and forget the lost nearby nodes."""
        if not self._send_gather_press(snapshot, target, dry=dry):
            return False
        if lost_nearby:
            self._gather_vicinity_ids -= lost_nearby
        if reason:
            distance = self._distance_to_target(snapshot, target)
            distance_text = "unknown" if distance is None else f"{distance:.2f}"
            harvested = getattr(self, "_gather_harvested_id", None)
            self._log(
                "gather retry press",
                f"reason: {reason}; selected id {target.get('id')}, "
                f"harvested id {harvested}, "
                f"distance to selected {distance_text}",
            )
        return True

    def _send_gather_press(
        self,
        snapshot: dict[str, Any],
        target: dict[str, Any],
        *,
        dry: bool = True,
    ) -> bool:
        """Press the gather key once and count the try for the target node."""
        if not self._press_gather_now(snapshot, target):
            return False
        now = time.monotonic()
        self._gather_press_pending = False
        self._gather_presses += 1
        if dry:
            self._gather_dry_presses += 1
        self._gather_next_press_at = now + GATHER_RETRY_SECONDS
        if self._gather_started_at is None:
            self._gather_started_at = now
        if self._gather_last_progress_at is None:
            self._gather_last_progress_at = now
        self.set_status(
            f"Gathering {_resource_label(target)} "
            f"(try {self._gather_presses}/{GATHER_MAX_PRESSES})"
        )
        return True

    def _abandon_gather(
        self, target: dict[str, Any], amount: int | None
    ) -> None:
        """Leave a node that still has charges, and say how many are left."""
        left = "charges left: unknown" if amount is None else f"{amount} charges left"
        self._start_post_gather(
            f"Stopped gathering {_resource_label(target)}: {left} after "
            f"{self._gather_presses} tries"
        )

    def _skip_empty_target(self, target: dict[str, Any]) -> None:
        """Drop a node that has no charges left and say so."""
        self._unreachable_ids[target.get("id")] = time.monotonic()
        self._memory().remember_node(target.get("id"), time.monotonic())
        self._defense_resume_node_id = None
        self._selected_resource_id = None
        self._target_resource = None
        self._gather_target = None
        self._gather_cluster_ids = set()
        self._gather_vicinity_ids = set()
        self._gather_presses = 0
        self._gather_corrections = 0
        self._gather_press_pending = False
        self._gather_dry_presses = 0
        self._gather_started_at = None
        self._gather_amount = None
        self._gather_last_progress_at = None
        self._gather_next_press_at = None
        self._gather_nearby_amounts = {}
        self._gather_harvested_id = None
        self._gather_selected_started = False
        self._gather_wrong_retries = 0
        self._gather_wrong_next_at = None
        self._gather_check_logged = None
        self._gather_resume_needed = False
        self._path_goal_grid = None
        self._waypoints = []
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._active_dirs = []
        self._active_speed = 1.0
        self._clear_ability_node()
        self._auto_move_phase = "travel"
        self._log("gather end", f"Skipped {_resource_label(target)}: no charges left")
        self.set_status(f"Skipping {_resource_label(target)}: no charges left")

    def _start_post_gather(self, status: str | None = None) -> None:
        gamepad = self._virtual_gamepad
        if gamepad is not None:
            try:
                gamepad.release()
                gamepad.tap_left_thumb()
            except (OSError, RuntimeError) as exc:
                self._stop_auto_move(f"Post-gather action failed: {exc}")
                return
        # The relay can keep a depleted node in the resource list until its TTL
        # ends, so drop the nodes of this gather from the next target choice.
        now = time.monotonic()
        memory = self._memory()
        memory.remember_nodes(self._gather_cluster_ids, now)
        gather_target = getattr(self, "_gather_target", None)
        if isinstance(gather_target, Mapping):
            memory.remember_node(gather_target.get("id"), now)
        for entity_id in self._gather_cluster_ids:
            self._unreachable_ids[entity_id] = now
        # The node is gone or finished: drop its target and route now, so the
        # route line and the stick never follow it to the old node.
        self._clear_gather_state()
        self._clear_route_state()
        # Drop old fight, defense, dismount and saved-node state before the
        # post-gather mount step. A held cast button or old stick input must
        # not block the mount key.
        self._release_cast()
        self._clear_defense_flags()
        self._clear_fight()
        self._clear_ability_node()
        self._defense_resume_node_id = None
        self._clear_mount_return()
        self._last_mounted = None
        self._combat_pause_active = False
        self._fight_flag_latched = False
        self._fight_last_health = None
        self._active_dirs = []
        self._active_speed = 1.0
        self._auto_move_phase = "post_gather"
        self._remount_deadline = time.monotonic() + POST_GATHER_DELAY_SECONDS
        self._log("gather end", status or "Resource depleted")
        self.set_status(status or "Resource depleted; preparing next target")

    def _clear_prepath(self) -> None:
        """Drop the route that was prepared for the next resource."""
        self._prepath_target = None
        self._prepath_waypoints = []
        self._prepath_goal_grid = None
        self._prepath_start_grid = None
        self._prepath_direct = False

    def _apply_prepath(self) -> bool:
        """Start travel with the route that was computed during the gather."""
        target = self._prepath_target
        waypoints = self._prepath_waypoints
        goal_grid = self._prepath_goal_grid
        direct = bool(getattr(self, "_prepath_direct", False))
        self._clear_prepath()
        if target is None or goal_grid is None:
            return False
        if not waypoints and not direct:
            return False
        self._target_resource = dict(target)
        self._selected_resource_id = target.get("id")
        self._memory().remember_node(target.get("id"), time.monotonic())
        self._path_goal_grid = goal_grid
        self._waypoints = list(waypoints)
        self._route_direct = direct
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._active_speed = 1.0
        self._log_target_once(target)
        self.set_status(f"Next target: {_resource_label(target)}")
        return True

    def _pick_resource(
        self,
        snapshot: Mapping[str, Any],
        lpx: float,
        lpy: float,
        *,
        exclude_ids: set[Any] | None = None,
        keep_selected: bool = False,
        report_empty: bool = True,
        remember: bool = False,
    ) -> dict[str, Any] | None:
        """Return the best node from the shared node filter, or ``None``.

        This is the one node pick for the next-node pick, the live route target
        and the kept-target check. The shared filter decides the allowed nodes.
        Blocked nodes are dropped here, and the smart pick scores the rest.
        """
        resources = snapshot.get("resources") or []
        if not resources and keep_selected:
            self._selected_resource_id = None
            return None
        allowed = self._filtered_node_resources(snapshot, apply_min_amount=False)
        minimum = self._min_node_amount_value()
        full = [item for item in filter_nodes(allowed, min_amount=minimum)]
        now = time.monotonic()
        if keep_selected:
            present_ids = {
                item.get("id") for item in resources if isinstance(item, Mapping)
            }
            unreachable = getattr(self, "_unreachable_ids", {})
            self._unreachable_ids = {
                key: stamp
                for key, stamp in unreachable.items()
                if key in present_ids and now - stamp < UNREACHABLE_RETRY_SECONDS
            }
            selected_id = self._selected_resource_id
            if selected_id is not None:
                full_ids = {item.get("id") for item in full}
                selected = next(
                    (item for item in full if item.get("id") == selected_id),
                    None,
                )
                if (
                    selected is not None
                    and selected_id in full_ids
                    and selected_id not in self._unreachable_ids
                    and selected_id not in self._no_route_set()
                ):
                    return dict(selected)
                self._selected_resource_id = None
        excluded = set(exclude_ids or ())
        unreachable_ids = getattr(self, "_unreachable_ids", {})
        no_route = self._no_route_set()
        allowed_unblocked = [
            item
            for item in allowed
            if item.get("id") not in excluded
            and item.get("id") not in unreachable_ids
            and item.get("id") not in no_route
        ]
        candidates = [
            item
            for item in full
            if item.get("id") not in excluded
            and item.get("id") not in unreachable_ids
            and item.get("id") not in no_route
        ]
        if allowed_unblocked and not candidates and report_empty:
            self.set_status("No full enough node in view")
        if not candidates:
            return None
        picked = self._pick_from_candidates(
            candidates, lpx, lpy, snapshot=dict(snapshot)
        )
        if picked is not None and remember:
            self._memory().remember_node(picked.get("id"), time.monotonic())
        return picked

    def _select_next_resource(
        self,
        snapshot: dict[str, Any],
        lpx: float,
        lpy: float,
        exclude_ids: set[Any],
        *,
        report_empty: bool = True,
    ) -> dict[str, Any] | None:
        """Return the best allowed resource that is not in ``exclude_ids``."""
        return self._pick_resource(
            snapshot,
            lpx,
            lpy,
            exclude_ids=exclude_ids,
            report_empty=report_empty,
            remember=True,
        )

    def _memory(self) -> NodeMemory:
        """Return the node memory, and make it when a test skips ``__init__``."""
        memory = getattr(self, "_node_memory", None)
        if not isinstance(memory, NodeMemory):
            memory = NodeMemory()
            self._node_memory = memory
        return memory

    def _remember_danger_at_player(
        self,
        snapshot: dict[str, Any] | None,
        node: Mapping[str, Any] | None = None,
        now: float | None = None,
    ) -> None:
        """Remember the player spot, or the node spot, as recent danger."""
        now_value = time.monotonic() if now is None else float(now)
        snapshot = snapshot or {}
        local_player = snapshot.get("localPlayer") or {}
        coords: tuple[float, float] | None = None
        if isinstance(local_player, Mapping):
            try:
                px = float(local_player.get("x"))
                py = float(local_player.get("y"))
            except (TypeError, ValueError):
                coords = None
            else:
                if math.isfinite(px) and math.isfinite(py):
                    coords = (px, py)
        if coords is None and isinstance(node, Mapping):
            try:
                nx = float(node.get("x"))
                ny = float(node.get("y"))
            except (TypeError, ValueError):
                nx = ny = math.nan
            if math.isfinite(nx) and math.isfinite(ny):
                coords = (nx, ny)
        if coords is not None:
            self._memory().remember_danger(coords[0], coords[1], now_value)

    def _remember_death_if_needed(
        self, snapshot: dict[str, Any], now: float | None = None
    ) -> None:
        """Remember the spot once when the local player is dead."""
        local_player = snapshot.get("localPlayer") or {}
        health = (
            _health_value(local_player) if isinstance(local_player, Mapping) else None
        )
        dead = health is not None and health <= 0.0
        was_dead = bool(getattr(self, "_player_dead_seen", False))
        if dead:
            if not was_dead:
                self._remember_danger_at_player(snapshot, None, now)
            self._player_dead_seen = True
        else:
            self._player_dead_seen = False

    def _mob_world_positions(self, snapshot: dict[str, Any]) -> list[tuple[float, float]]:
        """Return the world position of every live mob in the snapshot."""
        positions: list[tuple[float, float]] = []
        for mob in snapshot.get("mobs") or []:
            if not isinstance(mob, Mapping):
                continue
            health = mob.get("health")
            if (
                isinstance(health, (int, float))
                and not isinstance(health, bool)
                and float(health) <= 0.0
            ):
                continue
            try:
                mx = float(mob.get("x"))
                my = float(mob.get("y"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(mx) and math.isfinite(my):
                positions.append((mx, my))
        return positions

    def _active_zone_danger_info(self) -> tuple[str, str]:
        """Return the active zone PvP type and zone type, or empty strings."""
        alignment = getattr(self, "_map_alignment", None)
        meta = getattr(alignment, "active_metadata", None)
        if meta is None:
            return "", ""
        return (
            str(getattr(meta, "pvp_type", "") or ""),
            str(getattr(meta, "zone_type", "") or ""),
        )

    def _smart_route_metrics(
        self,
        snapshot: dict[str, Any],
        candidates: list[dict[str, Any]],
        lpx: float,
        lpy: float,
    ) -> tuple[dict[Any, float] | None, dict[Any, float] | None]:
        """Return the route distance and walk time for each candidate.

        The distance comes from the same A* route that the bot walks, so a wall
        or a mob detour makes a node cost more than its straight-line distance.
        When there is no mask or route grid, the pick falls back to the straight
        line in :func:`pick_node`.
        """
        alignment = getattr(self, "_map_alignment", None)
        bounds = getattr(alignment, "active_bounds", None)
        grid = getattr(self, "_walkable_grid", None)
        width = int(getattr(self, "_grid_width", 0) or 0)
        height = int(getattr(self, "_grid_height", 0) or 0)
        if (
            bounds is None
            or grid is None
            or width <= 0
            or height <= 0
            or len(grid) < height
            or any(len(row) < width for row in grid[:height])
        ):
            return None, None
        if self._mask_is_missing():
            # No height mask: the route is a straight line, so the real route
            # distance is the straight-line distance.
            return None, None
        try:
            penalties = self._mob_penalty_cells(snapshot)
        except (AttributeError, TypeError, ValueError):
            penalties = {}
        grid_kwargs = dict(
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=width,
            grid_height=height,
        )
        start_grid = world_to_grid(lpx, lpy, **grid_kwargs)
        distances: dict[Any, float] = {}
        times: dict[Any, float] = {}
        for item in candidates:
            item_id = item.get("id")
            if item_id is None:
                continue
            try:
                tx = float(item.get("x"))
                ty = float(item.get("y"))
            except (TypeError, ValueError):
                distances[item_id] = math.inf
                times[item_id] = math.inf
                continue
            if not (math.isfinite(tx) and math.isfinite(ty)):
                distances[item_id] = math.inf
                times[item_id] = math.inf
                continue
            goal_float = world_to_grid(tx, ty, **grid_kwargs)
            try:
                cells = self._route_cells(start_grid, goal_float, penalties=penalties)
            except (AttributeError, TypeError, ValueError):
                cells = None
            if cells is None:
                distances[item_id] = math.inf
                times[item_id] = math.inf
                continue
            world_points = [
                grid_to_world(gx, gy, **grid_kwargs) for gx, gy in cells
            ]
            length = _route_length((lpx, lpy), world_points)
            if world_points:
                anchor = world_points[-1]
                leg = math.hypot(tx - anchor[0], ty - anchor[1])
                if leg > 0.0 and self._segment_is_walkable(anchor, (tx, ty)):
                    length += leg
            distances[item_id] = length
            times[item_id] = length / WALK_UNITS_PER_SECOND
        return distances, times

    def _pick_from_candidates(
        self,
        candidates: list[dict[str, Any]],
        lpx: float,
        lpy: float,
        *,
        snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Return the smart pick from the candidates."""
        snapshot = snapshot or {}
        memory = self._memory()
        now = time.monotonic()
        memory.prune(now)
        route_distances, route_times = self._smart_route_metrics(
            snapshot, candidates, lpx, lpy
        )
        zone_pvp_type, zone_type = self._active_zone_danger_info()
        picked = pick_node(
            candidates,
            self._node_order(),
            origin=(lpx, lpy),
            prefer_higher_tier=self._prefers_higher_tier(),
            smart=True,
            route_distances=route_distances,
            route_times=route_times,
            mob_positions=self._mob_world_positions(snapshot),
            zone_pvp_type=zone_pvp_type,
            zone_type=zone_type,
            recent_danger=memory.danger_spots,
            recent_nodes=memory.recent_nodes,
            now=now,
        )
        return dict(picked) if picked is not None else None

    def _prepare_next_path(self, snapshot: dict[str, Any]) -> None:
        """Pick the next resource and solve its route while a node is gathered.

        Gathering takes several seconds. This method uses that time to pick the
        next node and to run A* once, so travel starts at once when the current
        node is depleted. It does nothing when the stored route is still valid.
        """
        if not self._path_to_resource.get():
            self._clear_prepath()
            return
        local_player = snapshot.get("localPlayer") or {}
        if "x" not in local_player or "y" not in local_player:
            return
        lpx = float(local_player.get("x", 0.0))
        lpy = float(local_player.get("y", 0.0))
        self._ensure_walkable_grid()
        if self._walkable_grid is None or self._grid_width <= 0 or self._grid_height <= 0:
            self._clear_prepath()
            return
        exclude_ids = set(self._gather_cluster_ids)
        current = self._gather_target
        if current is not None and current.get("id") is not None:
            exclude_ids.add(current.get("id"))
        next_target = self._select_next_resource(
            snapshot,
            lpx,
            lpy,
            exclude_ids,
            # While a node is gathered, the status line speaks about the gather.
            report_empty=self._auto_move_phase != "gathering",
        )
        if next_target is None:
            self._clear_prepath()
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
        stored_start = self._prepath_start_grid
        if (
            stored_start is not None
            and self._prepath_target is not None
            and self._prepath_target.get("id") == next_target.get("id")
            and self._prepath_waypoints
            and math.hypot(stored_start[0] - start_grid[0], stored_start[1] - start_grid[1])
            <= PREPATH_REUSE_CELLS
        ):
            return

        goal_grid_float = world_to_grid(
            float(next_target.get("x", 0.0)),
            float(next_target.get("y", 0.0)),
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=self._grid_width,
            grid_height=self._grid_height,
        )
        goal_cell = (int(math.floor(goal_grid_float[0])), int(math.floor(goal_grid_float[1])))
        if self._mask_is_missing():
            # No height mask for this zone: the prepath is the straight line.
            self._prepath_target = dict(next_target)
            self._prepath_waypoints = [goal_cell]
            self._prepath_goal_grid = goal_cell
            self._prepath_start_grid = start_grid
            self._prepath_direct = True
            return
        waypoints = self._route_cells(
            start_grid,
            goal_grid_float,
            penalties=self._mob_penalty_cells(snapshot),
        )
        if waypoints is None:
            # No walkable route: skip this node for the rest of the session.
            self._mark_no_route(next_target)
            self._clear_prepath()
            return
        self._prepath_target = dict(next_target)
        self._prepath_waypoints = waypoints
        self._prepath_goal_grid = goal_cell
        self._prepath_start_grid = start_grid
        self._prepath_direct = False

    def _update_gathering(self, snapshot: dict[str, Any]) -> None:
        if self._combat_pause_active:
            return
        if self._auto_move_phase == "post_gather":
            if self._remount_deadline is not None and time.monotonic() >= self._remount_deadline:
                # A gather leaves the character on foot, and so does a fight
                # during the gather. The same check that runs before every
                # walk runs here: the stick stops, the mount key is pressed,
                # and only ``mounted`` true starts the walk.
                if not self._ensure_mounted_for_walk(snapshot):
                    if getattr(self, "_walk_mount_presses", 0) <= MOUNT_WALK_PRESS_TRIES:
                        self.set_status("Gather done; mounting before walk")
                    return
                self._auto_move_phase = "travel"
                self._gather_target = None
                self._remount_deadline = None
                self._defense_resume_node_id = None
                self._selected_resource_id = None
                self._target_resource = None
                self._path_goal_grid = None
                self._waypoints = []
                self._route_direct = False
                self._path_arrived = False
                self._path_unreachable = False
                self._final_approach_active = False
                self._approach_started_at = None
                self._active_speed = 1.0
                self._progress_target_id = None
                self._last_progress_position = None
                self._last_progress_at = None
                # The gather is over: only now pick the next node and walk it.
                self._prepare_next_path(snapshot)
                if not self._apply_prepath():
                    # No next node is visible now. Stay in travel and look
                    # again on the next poll, instead of stopping the loop.
                    self._mark_dirty()
            return

        if self._auto_move_phase != "gathering":
            return
        self._check_under_attack_after_arrival(snapshot)
        target = self._gather_target
        if target is None:
            return

        harvest_item = self._harvest_added_item(snapshot, target)
        live = self._live_target(snapshot, target)
        node_amount = _node_amount(snapshot, target)
        if live is None:
            # The target node left the feed: it has no charges left.
            self._start_post_gather()
            return
        if node_amount is not None and node_amount <= 0:
            # The feed still lists the node but reports no charges.
            self._start_post_gather()
            return
        if not self._target_node_visible(target, snapshot, apply_min_amount=False):
            # A tier or type filter now hides the node we are gathering.
            self._drop_hidden_target(target, snapshot)
            return

        target_id = target.get("id")
        now = time.monotonic()
        previous_amount = self._gather_amount
        self._gather_amount = node_amount
        target_dropped = (
            node_amount is not None
            and previous_amount is not None
            and node_amount < previous_amount
        )

        # The feed has no harvest-start event with a node id. Event 46 gives
        # the resource id and its new charge size, and size 0 removes the
        # node. Read the harvested node from the charge change or the loss of
        # the nodes around the selected one.
        nearby_now = self._gather_vicinity_amounts(snapshot, target)
        previous_nearby = getattr(self, "_gather_nearby_amounts", {}) or {}
        changed_nearby: Any = None
        biggest_drop = 0
        for node_id, before in previous_nearby.items():
            if node_id == target_id:
                continue
            if node_id not in nearby_now:
                if changed_nearby is None:
                    changed_nearby = node_id
                continue
            after = nearby_now.get(node_id)
            if before is not None and after is not None and after < before:
                drop = before - after
                if drop > biggest_drop:
                    biggest_drop = drop
                    changed_nearby = node_id
        self._gather_nearby_amounts = nearby_now

        previous_harvested = getattr(self, "_gather_harvested_id", None)
        harvested_id = previous_harvested
        if target_dropped:
            harvested_id = target_id
        elif changed_nearby is not None:
            harvested_id = changed_nearby
        self._gather_harvested_id = harvested_id
        if harvested_id is not None and harvested_id != target_id:
            if harvested_id != previous_harvested:
                # A new wrong node: press the selected node at once.
                self._gather_wrong_next_at = now
                self._gather_wrong_retries = 0

        selected_started = bool(getattr(self, "_gather_selected_started", False))
        if target_dropped:
            selected_started = True
        elif (
            node_amount is None
            and harvest_item
            and (harvested_id is None or harvested_id == target_id)
        ):
            selected_started = True
        self._gather_selected_started = selected_started
        if target_dropped:
            # The selected node lost charges: its harvest started.
            self._gather_harvested_id = target_id
            harvested_id = target_id
            self._gather_wrong_retries = 0
            self._gather_wrong_next_at = None

        # Another node that sits next to the target can take the press. Keep
        # the ids of the checked ring, so a vanished node is also caught by
        # the older nearby-gone rule.
        nearby_ids: set[Any] = set()
        for resource in self._gather_cluster(
            snapshot, target, radius=GATHER_VICINITY_RADIUS
        ):
            node_id = resource.get("id")
            if node_id is None:
                continue
            nearby_amount = _node_amount(snapshot, resource)
            if nearby_amount is not None and nearby_amount <= 0:
                continue
            nearby_ids.add(node_id)
        # A node that shows up next to the target after the press also counts.
        self._gather_vicinity_ids |= nearby_ids
        lost_nearby = self._gather_vicinity_ids - nearby_ids

        # The gather key only works inside the reach of the node. A press from
        # outside does nothing, so walk in first and press on a later snapshot.
        target_distance = self._distance_to_target(snapshot, target)
        if target_distance is None:
            return
        in_reach = target_distance <= self._gather_reach()

        # Clear log line: selected id, harvested id, distance to the selected
        # node. One line per change, so the run log stays short.
        check_signature = (target_id, harvested_id, selected_started, in_reach)
        if check_signature != getattr(self, "_gather_check_logged", None):
            self._gather_check_logged = check_signature
            self._log(
                "gather check",
                f"selected id {target_id}, harvested id {harvested_id}, "
                f"distance to selected {target_distance:.2f}, "
                f"in reach {in_reach}, selected harvest started {selected_started}",
            )

        if harvest_item:
            self._gather_last_item_at = now

        # Progress means the target node lost charges. An item from a
        # neighbour must not count, or a press on the wrong node keeps the bot
        # waiting on a target that never fills. When the feed gives no amount,
        # item growth is the only signal.
        target_progress = target_dropped or (
            node_amount is None
            and harvest_item
            and (harvested_id is None or harvested_id == target_id)
        )
        if target_progress:
            self._gather_last_progress_at = now
            self._gather_dry_presses = 0

        if self._cast_spec is not None:
            return

        # Safety limit: a node that keeps its charges and gives nothing must
        # not hold the bot forever.
        if (
            self._gather_presses >= GATHER_MAX_PRESSES
            or self._gather_dry_presses >= GATHER_MAX_DRY_PRESSES
            or (
                self._gather_started_at is not None
                and now - self._gather_started_at >= GATHER_MAX_SECONDS
            )
        ):
            self._abandon_gather(target, node_amount)
            return

        if not in_reach:
            if self._gather_presses < GATHER_MAX_PRESSES:
                # The first press was skipped, or the character drifted out of
                # reach after a press that did nothing. Press again once the
                # correction steps bring it inside the reach.
                self._gather_press_pending = True
            # Walk toward the selected node. The wrong-node check never clears
            # the stored route or the walk directions.
            self._correct_toward_target(snapshot, target)
            return
        self._gather_corrections = 0

        # Combat canceled the harvest, so start the same node again.
        if self._gather_resume_needed:
            self._gather_resume_needed = False
            if not self._send_gather_again(
                snapshot, target, lost_nearby, reason="combat ended"
            ):
                return
            self.set_status(f"Combat ended; gathering {_resource_label(target)} again")
            return

        # Direct wrong-node fallback. While gathering, if the harvested node id
        # is not the selected target id, press the selected node again. Keep a
        # short cooldown between tries and stop when the selected harvest
        # starts or the node is empty.
        wrong_harvested = harvested_id is not None and harvested_id != target_id
        if wrong_harvested:
            retries = int(getattr(self, "_gather_wrong_retries", 0))
            if retries < GATHER_WRONG_MAX_RETRIES:
                ready_at = getattr(self, "_gather_wrong_next_at", None)
                if ready_at is not None and now < ready_at:
                    return
                reason = f"harvested id {harvested_id} is not selected id {target_id}"
                if not self._send_gather_again(
                    snapshot, target, lost_nearby, reason=reason, dry=False
                ):
                    return
                self._gather_wrong_retries = retries + 1
                self._gather_wrong_next_at = now + GATHER_WRONG_RETRY_SECONDS
                if harvested_id in lost_nearby:
                    self.set_status(
                        f"Nearby node gone; gathering {_resource_label(target)} again"
                    )
                else:
                    self.set_status(
                        f"Wrong node harvested; pressing {_resource_label(target)} again"
                    )
                return

        if lost_nearby:
            if not self._send_gather_again(
                snapshot, target, lost_nearby, reason="nearby node gone"
            ):
                return
            self.set_status(
                f"Nearby node gone; gathering {_resource_label(target)} again"
            )
            return

        # The first press was skipped because the character was still too far.
        # It is owed once a snapshot shows the character inside the reach and
        # the position has settled after the last correction step.
        if self._gather_press_pending:
            if self._gather_next_press_at is None or now >= self._gather_next_press_at:
                self._send_gather_again(
                    snapshot, target, lost_nearby, reason="owed arrival press"
                )
                return

        # Keep gathering while the node holds charges. One press can take only
        # part of a node, and a press can land on a neighbour, so press again
        # when no charge left the node for a while. In reach with no harvest
        # started on the selected node also presses again.
        last_activity = max(
            (
                value
                for value in (self._gather_last_press_at, self._gather_last_progress_at)
                if value is not None
            ),
            default=None,
        )
        if last_activity is None or now - last_activity >= GATHER_RETRY_SECONDS:
            reason = (
                "in reach of selected node but its harvest has not started"
                if not selected_started
                else "no charge change on selected node"
            )
            self._send_gather_again(
                snapshot, target, lost_nearby, reason=reason
            )

    def _skip_unreachable_target(self, target: dict[str, Any]) -> None:
        """Give up on one node and let travel pick the next resource.

        The node can sit behind a wall that the height mask reads as open, or the
        game can refuse the gather from the cell that the path reached. Only that
        node is dropped; auto move keeps running.
        """
        self._unreachable_ids[target.get("id")] = time.monotonic()
        self._defense_resume_node_id = None
        self._gather_target = None
        self._gather_cluster_ids = set()
        self._gather_vicinity_ids = set()
        self._gather_presses = 0
        self._gather_corrections = 0
        self._gather_press_pending = False
        self._gather_dry_presses = 0
        self._gather_started_at = None
        self._gather_amount = None
        self._gather_last_progress_at = None
        self._gather_next_press_at = None
        self._gather_resume_needed = False
        self._gather_inventory = {}
        self._gather_last_item_at = None
        self._gather_last_press_at = None
        self._gather_nearby_amounts = {}
        self._gather_harvested_id = None
        self._gather_selected_started = False
        self._gather_wrong_retries = 0
        self._gather_wrong_next_at = None
        self._gather_check_logged = None
        self._remount_deadline = None
        self._clear_prepath()
        self._selected_resource_id = None
        self._target_resource = None
        self._path_goal_grid = None
        self._waypoints = []
        self._active_dirs = []
        self._active_speed = 1.0
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._progress_target_id = None
        self._last_progress_position = None
        self._last_progress_at = None
        self._clear_ability_node()
        self._auto_move_phase = "travel"
        self.set_status(f"Could not reach {_resource_label(target)}; skipping it")

    def _spell_ready_for_cast(
        self,
        spec: CastSpec,
        slot: int,
        feed: dict[str, Any],
        now: float,
    ) -> bool:
        """Use the feed cooldown for the slot when it is present, else local."""
        remaining = defense_rules.feed_spell_remaining(feed, slot)
        if remaining is not None:
            return remaining <= 0.0
        return self._combat_cooldowns.is_ready(spec.name, now)

    def _update_casting(self, snapshot: dict[str, Any]) -> None:
        """Cast the first ready combat spell while the character is attacked."""
        now = time.monotonic()
        feed = defense_rules.combat_feed(snapshot)
        auto_defense = self._auto_defense_on()
        if auto_defense and not getattr(self, "_defense_active", False):
            # No auto defense spell presses while the bot is not defending.
            return
        if auto_defense and self._defense_mounted_blocks(snapshot):
            # No attack spell, interrupt or confirm while mounted or dismounting.
            if self._cast_spec is not None:
                self._release_cast()
            return
        if auto_defense and getattr(self, "_defense_active", False):
            if not self._defense_target_valid(snapshot, feed, now):
                # The target died, left range or has not hit lately: stop any
                # cast and do not press another button.
                if self._cast_spec is not None:
                    self._release_cast()
                self._defense_target_id = None
                self._defense_target_kind = None
                return
        if self._cast_spec is not None:
            if self._cast_release_at is not None and now >= self._cast_release_at:
                spec = self._cast_spec
                self._release_cast()
                if spec.confirm and not self._cast_confirmed:
                    # A spell that needs a confirmation gets one more press.
                    if self._press_spell(spec, now) is None:
                        return
                    self._cast_confirmed = True
                    self.set_status(f"Combat: confirm {spec.name}")
                    return
                # The cooldown starts when the last press of the spell ends.
                self._combat_cooldowns.mark_cast(spec, now)
                # A release must not shorten the wait set by the cast time.
                self._next_action_at = max(
                    self._next_action_at, now + CAST_SPACING_SECONDS
                )
            return
        if self._ability_holding():
            # Wait after the LT press before the next spell.
            return
        if defense_rules.feed_disabled(feed):
            # No spell press while stunned or knocked down.
            return
        if auto_defense and getattr(self, "_defense_retreating", False):
            return
        if defense_rules.feed_casting(feed):
            # The game says a cast is still in progress.
            return
        if not self._combat_casting_enabled.get() or not self._auto_move_enabled:
            return
        if self._snapshot_is_stale():
            return
        # Cast only in a fight that the bot tracked itself, so a mob that did
        # not attack is never the target of a leftover fight.
        if not self._update_fight_state(snapshot):
            return
        if auto_defense and not self._defense_target_valid(snapshot, feed, now):
            if self._cast_spec is not None:
                self._release_cast()
            self._defense_target_id = None
            self._defense_target_kind = None
            return
        energy = defense_rules.feed_energy(feed)
        if energy is not None and energy <= 0.0:
            # No energy in the feed: wait for EnergyUpdate before a spell.
            return
        if auto_defense:
            interrupt_name = self._interrupt_spell_value()
            if (
                defense_rules.feed_enemy_cast(feed) is not None
                and interrupt_name != "off"
            ):
                interrupt_spec = None
                for index, candidate in enumerate(self._spells):
                    if (
                        candidate.name == interrupt_name
                        and candidate.enabled
                        and self._spell_ready_for_cast(candidate, index, feed, now)
                    ):
                        interrupt_spec = candidate
                        break
                if interrupt_spec is not None:
                    release_at = self._press_spell(interrupt_spec, now)
                    if release_at is None:
                        return
                    self._next_action_at = max(
                        release_at + CAST_SPACING_SECONDS,
                        now + max(0.0, float(interrupt_spec.cast_time)),
                    )
                    self.set_status(f"Combat: interrupt {interrupt_spec.name}")
                    return
        if now < self._next_action_at:
            return
        spec = None
        for index, candidate in enumerate(self._spells):
            if candidate.enabled and self._spell_ready_for_cast(
                candidate, index, feed, now
            ):
                spec = candidate
                break
        if spec is None:
            return
        release_at = self._press_spell(spec, now)
        if release_at is None:
            return
        # The button is only held long enough for the game to read it. The
        # cast-time field sets the wait until the next cast, so a long cast is
        # not cut off by another spell.
        self._next_action_at = max(
            release_at + CAST_SPACING_SECONDS,
            now + max(0.0, float(spec.cast_time)),
        )
        suffix = " (confirm)" if spec.confirm else ""
        if spec.cast_time > 0.0:
            suffix += f" (next in {spec.cast_time:.1f} s)"
        self.set_status(f"Combat: cast {spec.name}{suffix}")

    def _press_spell(self, spec: CastSpec, now: float) -> float | None:
        """Press the button of ``spec`` and return the time to release it."""
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return None
        try:
            gamepad.release()
            if spec.modifier == "left_trigger":
                gamepad.set_left_trigger(255)
            gamepad.press_button(spec.button)
        except (OSError, RuntimeError, ValueError) as exc:
            self._release_cast()
            self._stop_auto_move(f"Combat casting stopped: {exc}")
            return None
        self._cast_spec = spec
        self._cast_confirmed = False
        self._cast_release_at = now + CAST_HOLD_SECONDS
        return self._cast_release_at

    def _release_cast(self) -> None:
        """Release the button of the active cast, if any."""
        spec = self._cast_spec
        self._cast_spec = None
        self._cast_release_at = None
        if spec is None:
            return
        gamepad = self._virtual_gamepad
        if gamepad is None:
            return
        try:
            gamepad.release_button(spec.button)
            if spec.modifier == "left_trigger":
                gamepad.set_left_trigger(0)
        except (OSError, RuntimeError, ValueError):
            pass

    def recompute_path(self) -> None:
        """Force A* path recalculation on the next UI tick."""
        self._clear_prepath()
        self._waypoints = []
        self._route_direct = False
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
        """Right-click a node to gather it, or empty map to walk to that point."""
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
        if best_id is not None:
            # A node click keeps the old behaviour: gather that node.
            self._walk_point = None
            self._selected_resource_id = best_id
            self.recompute_path()
            return
        # Empty space: one walk trip to the clicked point.
        self._start_walk_to_point(float(event.x), float(event.y))

    def _start_walk_to_point(self, screen_x: float, screen_y: float) -> bool:
        """Walk to a canvas click, using the same screen to map conversion."""
        world_x, world_y = self.screen_to_world(screen_x, screen_y)
        return self._walk_to_world_point(world_x, world_y)

    def _walk_to_world_point(self, world_x: float, world_y: float) -> bool:
        """Start one auto move trip to a map point, and say whether it started."""
        bounds = self._map_alignment.active_bounds
        half = float(bounds.extent) / 2.0
        if (
            abs(world_x - bounds.center_x) > half
            or abs(world_y - bounds.center_y) > half
        ):
            self.set_status("Walk point is outside the map")
            return False
        with self._lock:
            snapshot = self._latest_snapshot
        local_player = (snapshot or {}).get("localPlayer") or {}
        if "x" not in local_player or "y" not in local_player:
            self.set_status("Cannot walk to point: no player position yet")
            return False
        self._ensure_walkable_grid()
        if self._walkable_grid is None or self._grid_width <= 0 or self._grid_height <= 0:
            self.set_status("Cannot walk to point: no walkable map")
            return False
        grid = dict(
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=self._grid_width,
            grid_height=self._grid_height,
        )
        lpx = float(local_player.get("x", 0.0))
        lpy = float(local_player.get("y", 0.0))
        goal_float = world_to_grid(world_x, world_y, **grid)
        cells: list[GridPoint] = []
        direct = self._mask_is_missing()
        if direct:
            # No height mask for this zone: the walk is the straight line.
            point_x, point_y = world_x, world_y
            if not self._mask_notice_shown:
                self._mask_notice_shown = True
                self.set_status(NO_MASK_STATUS)
        else:
            # The same search as a node route. A click on blocked ground moves
            # to the nearest walkable cell before the route starts.
            cells = list(
                self._route_cells(
                    world_to_grid(lpx, lpy, **grid),
                    goal_float,
                    snap_goal=True,
                    penalties=self._mob_penalty_cells(snapshot or {}),
                )
                or []
            )
            if not cells:
                self.set_status("No path to the clicked point")
                return False
            goal = cells[-1]
            point_x, point_y = grid_to_world(goal[0], goal[1], **grid)
            goal_float = world_to_grid(point_x, point_y, **grid)
        if self._ensure_virtual_gamepad() is None:
            return False
        self._walk_point = (point_x, point_y)
        self._target_resource = {
            "id": None,
            "kind": "point",
            "x": point_x,
            "y": point_y,
        }
        self._selected_resource_id = None
        self._logged_target_id = None
        self._waypoints = list(cells)
        self._route_direct = direct
        self._path_goal_grid = (
            int(math.floor(goal_float[0])), int(math.floor(goal_float[1]))
        )
        self._path_arrived = False
        self._path_unreachable = False
        self._final_approach_active = False
        self._approach_started_at = None
        self._active_dirs = []
        self._active_speed = 1.0
        self._auto_move_phase = "travel"
        self._gather_target = None
        self._clear_prepath()
        self._auto_move_enabled = True
        self._auto_move_button.configure(text="Stop auto move")
        self._log("walk point", _resource_label(self._target_resource))
        # A clicked point starts a walk: make sure the character is mounted.
        self._ensure_mounted_for_walk(snapshot)
        self._update_virtual_gamepad()
        self._mark_dirty()
        return True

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

    def _log(self, action: str, detail: str = "") -> None:
        """Write one action line, when the debug log setting is on."""
        self._last_action = f"{action}: {detail}" if detail else action
        variable = getattr(self, "_debug_log_enabled", None)
        if variable is None:
            return
        try:
            enabled = bool(variable.get())
        except (AttributeError, tk.TclError):
            return
        if enabled:
            append_log(action, detail)

    def _log_target_once(self, target: dict[str, Any]) -> None:
        """Log a picked target only when it is not the target already logged."""
        target_id = target.get("id")
        if target_id == getattr(self, "_logged_target_id", None):
            return
        self._logged_target_id = target_id
        self._log("target picked", _resource_label(target))

    def _write_crash_report(self, error: BaseException) -> str | None:
        """Write the time, the last action and the error next to the log."""
        report = (
            f"time: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"last action: {getattr(self, '_last_action', 'none')}\n"
            f"error: {type(error).__name__}: {error}\n"
        )
        try:
            path = crash_report_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(report, encoding="utf-8")
        except OSError:
            return None
        return str(path)

    def close(self) -> None:
        """Request window closure from any thread."""
        try:
            self._root.after(0, self._close_window)
        except tk.TclError:
            pass

    def _close_window(self) -> None:
        try:
            enabled = bool(self._market_watch_enabled.get())
        except (AttributeError, tk.TclError):
            enabled = False
        if enabled:
            try:
                MARKET_FEED.save()
            except Exception:
                pass
        self._cancel_market_tick()
        self._stop_market_auto_refresh()
        self._stop_overlay()
        self._stop_phone_panel()
        self._save_settings()
        self._release_cast()
        if self._virtual_gamepad is not None:
            self._virtual_gamepad.close()
            self._virtual_gamepad = None
        self._auto_move_enabled = False
        self._root.destroy()

    def run(self, *, on_close: Any = None) -> None:
        """Start the Tkinter mainloop on the calling (main) thread."""

        def handle_close() -> None:
            try:
                if bool(self._market_watch_enabled.get()):
                    MARKET_FEED.save()
            except Exception:
                pass
            self._cancel_market_tick()
            self._stop_market_auto_refresh()
            self._stop_overlay()
            self._stop_phone_panel()
            self._save_settings()
            self._close_gamepad()
            if on_close is not None:
                on_close()
            self._root.destroy()

        self._root.protocol("WM_DELETE_WINDOW", handle_close)
        self._poll()
        try:
            self._root.mainloop()
        except BaseException as exc:
            # Keep the normal error output, then save a short report.
            traceback.print_exc()
            self._write_crash_report(exc)
            raise

    def _close_gamepad(self) -> None:
        self._release_cast()
        if self._virtual_gamepad is not None:
            self._virtual_gamepad.close()
            self._virtual_gamepad = None
        self._auto_move_enabled = False
        self._auto_move_phase = "travel"
        self._gather_target = None
        self._combat_pause_active = False
        self._clear_mount_return()
        self._gather_resume_needed = False
        self._clear_prepath()

    def _poll(self) -> None:
        with self._lock:
            snapshot = self._latest_snapshot
            status_override = self._status_override
            should_draw = self._dirty
            self._dirty = False

        self._update_panel_state()
        self._update_feed_indicator()
        self._update_game_start()
        self._update_session_cards()
        if snapshot is not None:
            self._update_player_alert(snapshot)
        else:
            self._hide_player_alert()
        self._update_rare_alert(snapshot)
        self._update_overlay(snapshot)

        if snapshot is not None:
            self._refresh_overview(snapshot)
            zone_changed = self._sync_zone_and_target(snapshot)
            combat_paused = self._update_combat_pause(snapshot)
            self._update_auto_defense(snapshot)
            ability_holding = self._ability_holding()
            # After the LT press, wait before the next mount or walk key.
            mount_returning = (
                False if ability_holding else self._update_mount(snapshot)
            )
            # One LT press at a node where the character is attacked. The press
            # owns the pad for its 2 s hold, so no walk or gather key follows.
            ability_pressed = self._update_dismount_ability(snapshot)
            # One check in front of every walk: the character must be mounted.
            # It runs on every poll, so a walk that is already running stops
            # when the feed reports the character on foot.
            mount_waiting = False
            if (
                self._auto_move_enabled
                and self._auto_move_phase == "travel"
                and not self._path_arrived
                and not combat_paused
                and not mount_returning
                and not getattr(self, "_defense_active", False)
            ):
                mount_waiting = not self._ensure_mounted_for_walk(snapshot)
            lerping = self._step_lerp(snap=zone_changed)
            # A gather or a remount must step on every poll, not only when the
            # view changes. Travel still repaths only when the view changes.
            route_due = (
                should_draw
                or zone_changed
                or lerping
                or (
                    self._auto_move_enabled
                    and self._auto_move_phase in ("gathering", "post_gather")
                )
            )
            if (
                route_due
                and not combat_paused
                and not mount_returning
                and not mount_waiting
                and not ability_pressed
                and not ability_holding
                and not getattr(self, "_defense_active", False)
            ):
                self._update_resource_path(snapshot)
            if should_draw or zone_changed or lerping:
                should_draw = True

        if snapshot is not None:
            self._update_casting(snapshot)

        self._update_virtual_gamepad()
        try:
            if should_draw:
                if snapshot is not None:
                    self._draw_snapshot(snapshot, status_override=status_override)
                else:
                    self._draw_empty(status_override=status_override)
        except tk.TclError:
            pass
        except Exception as exc:  # noqa: BLE001 - keep the UI alive
            traceback.print_exc()
            self._log("error", f"UI error: {exc}")
            self._status_var.set(f"UI error: {exc}")
        finally:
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
            self._walk_point = None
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
            self._remount_deadline = None
            self._combat_pause_active = False
            self._clear_fight()
            self._clear_defense_flags()
            self._defense_resume_node_id = None
            self._defense_last_harvest_cancel_ms = None
            self._gather_resume_needed = False
            self._clear_mount_return()
            self._mount_gate_reset()
            self._clear_ability_node()
            self._last_mounted = None
            self._mount_lost = False
            self._combat_ended_at = None
            self._clear_prepath()
            self._under_attack_alert_active = False
            self._release_cast()
            self._unreachable_ids.clear()
            self._no_route_set().clear()
            self._route_direct = False
            self._progress_target_id = None
            self._last_progress_position = None
            self._last_progress_at = None
            self._ensure_walkable_grid()

        local_player = snapshot.get("localPlayer") or {}
        lpx = float(local_player.get("x", 0.0))
        lpy = float(local_player.get("y", 0.0))
        self._target_hx = lpx
        self._target_hy = -lpy
        return zone_changed

    def _ensure_walkable_grid(self) -> None:
        """Build the walkable grid from the mask when the zone changes."""
        zone_key = (
            self._map_alignment.active_zone_id,
            self._map_alignment.active_session_id,
            self._map_alignment.active_mask_is_explicit,
        )
        if self._grid_zone_key == zone_key and self._walkable_grid is not None:
            return
        self._grid_zone_key = zone_key
        self._mask_notice_shown = False
        mask_img = self._map_alignment.active_mask_image
        if mask_img is None or not self._map_alignment.active_mask_is_explicit:
            # No height mask for this zone: there is nothing to walk around.
            self._mask_missing = True
            self._grid_step = ROUTE_GRID_STEP
            self._grid_width = GRID_MAX_SIZE
            self._grid_height = GRID_MAX_SIZE
            self._walkable_grid = [[True] * GRID_MAX_SIZE for _ in range(GRID_MAX_SIZE)]
            return
        self._mask_missing = False
        self._grid_step = ROUTE_GRID_STEP
        grid = build_route_grid(
            mask_img,
            step=ROUTE_GRID_STEP,
            padding=self._mask_padding,
            threshold=128,
        )
        self._grid_height = len(grid)
        self._grid_width = len(grid[0]) if self._grid_height else 0
        self._walkable_grid = grid

    def _mask_is_missing(self) -> bool:
        """Return True when the zone has no height mask to walk on."""
        return bool(getattr(self, "_mask_missing", False))

    def _route_is_direct(self) -> bool:
        """Return True when the route is the straight line, not grid cells."""
        return bool(getattr(self, "_route_direct", False))

    def _no_route_set(self) -> set[Any]:
        """Return the ids that have no walkable route this session."""
        ids = getattr(self, "_no_route_ids", None)
        if ids is None:
            ids = set()
            self._no_route_ids = ids
        return ids

    def _avoid_mobs_on(self) -> bool:
        """Return the Avoid mobs switch, or ``False`` when it is missing."""
        variable = getattr(self, "_avoid_mobs", None)
        try:
            return bool(variable.get()) if variable is not None else False
        except tk.TclError:
            return False

    def _mob_grid_positions(
        self, snapshot: dict[str, Any]
    ) -> list[tuple[float, float]]:
        """Return the grid position of every mob in the snapshot."""
        mobs = snapshot.get("mobs") or []
        if not mobs or self._grid_width <= 0 or self._grid_height <= 0:
            return []
        bounds = self._map_alignment.active_bounds
        grid = dict(
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=self._grid_width,
            grid_height=self._grid_height,
        )
        positions: list[tuple[float, float]] = []
        for mob in mobs:
            try:
                mx = float(mob.get("x"))
                my = float(mob.get("y"))
            except (AttributeError, TypeError, ValueError):
                continue
            if not (math.isfinite(mx) and math.isfinite(my)):
                continue
            positions.append(world_to_grid(mx, my, **grid))
        return positions

    def _mob_penalty_cells(
        self, snapshot: dict[str, Any]
    ) -> dict[GridPoint, float]:
        """Return the extra route cost for cells near a mob, or ``{}``."""
        if not self._avoid_mobs_on():
            return {}
        positions = self._mob_grid_positions(snapshot)
        if not positions:
            return {}
        radius = MOB_AVOID_RADIUS_CELLS
        span = int(math.ceil(radius))
        penalties: dict[GridPoint, float] = {}
        for gx, gy in positions:
            cx, cy = int(math.floor(gx)), int(math.floor(gy))
            for ny in range(max(0, cy - span), min(self._grid_height, cy + span + 1)):
                for nx in range(max(0, cx - span), min(self._grid_width, cx + span + 1)):
                    if math.hypot(nx + 0.5 - gx, ny + 0.5 - gy) > radius:
                        continue
                    penalties[(nx, ny)] = (
                        penalties.get((nx, ny), 0.0) + MOB_AVOID_PENALTY
                    )
        return penalties

    def _mob_route_signature(
        self,
        positions: list[tuple[float, float]],
        route_cells: list[GridPoint],
    ) -> tuple[GridPoint, ...]:
        """Return the mob cells that sit near the current route."""
        if not positions or not route_cells:
            return ()
        reach = MOB_AVOID_RADIUS_CELLS + 1.0
        near: list[GridPoint] = []
        for gx, gy in positions:
            cell = (int(math.floor(gx)), int(math.floor(gy)))
            if any(
                math.hypot(cell[0] - rx, cell[1] - ry) <= reach
                for rx, ry in route_cells
            ):
                near.append(cell)
        return tuple(sorted(near))

    def _route_cells(
        self,
        start_grid: tuple[float, float],
        goal_grid_float: tuple[float, float],
        *,
        snap_goal: bool = False,
        penalties: dict[GridPoint, float] | None = None,
    ) -> list[GridPoint] | None:
        """Return the route cells on the mask grid, or ``None`` for no route."""
        if self._walkable_grid is None or self._grid_width <= 0 or self._grid_height <= 0:
            return None
        goal_cell = (int(math.floor(goal_grid_float[0])), int(math.floor(goal_grid_float[1])))
        if snap_goal:
            snapped = nearest_walkable_cell(
                self._walkable_grid, goal_cell[0], goal_cell[1], max_radius=15
            )
            if snapped is None:
                return None
            goal_cell = snapped
        start_cell = (int(math.floor(start_grid[0])), int(math.floor(start_grid[1])))
        return route_on_grid(
            self._walkable_grid,
            start_cell,
            goal_cell,
            max_expanded=ROUTE_MAX_EXPANDED,
            penalty=penalties or None,
        )

    def _segment_is_walkable(
        self, start: tuple[float, float], end: tuple[float, float]
    ) -> bool:
        """Return True when the straight line between two points stays walkable.

        Every cell that the line touches must be walkable, not only the cells a
        midpoint sample would land in: a line that clips the corner of a blocked
        cell is refused, so a drawn leg never passes over blocked ground. Only
        the cell the line starts in and the cell it ends in are allowed, because
        the player can stand on blocked ground and a node can sit on it.
        """
        if self._mask_is_missing():
            return True
        grid_data = self._walkable_grid
        if grid_data is None or self._grid_width <= 0 or self._grid_height <= 0:
            return True
        bounds = self._map_alignment.active_bounds
        grid = dict(
            center_x=bounds.center_x,
            center_y=bounds.center_y,
            extent=bounds.extent,
            grid_width=self._grid_width,
            grid_height=self._grid_height,
        )
        ax, ay = world_to_grid(start[0], start[1], **grid)
        bx, by = world_to_grid(end[0], end[1], **grid)
        start_cell = (int(math.floor(ax)), int(math.floor(ay)))
        end_cell = (int(math.floor(bx)), int(math.floor(by)))
        for cell in line_cells(start_cell, end_cell):
            if cell == start_cell or cell == end_cell:
                continue
            if not (0 <= cell[0] < self._grid_width and 0 <= cell[1] < self._grid_height):
                return False
            if not grid_data[cell[1]][cell[0]]:
                return False
        return True

    def _mark_no_route(self, target: dict[str, Any] | None) -> None:
        """Say so, and never pick this node again in this session."""
        if target is not None and target.get("kind") == "point":
            self._walk_point = None
            self._stop_auto_move(NO_ROUTE_STATUS, error=False)
            return
        self.set_status(NO_ROUTE_STATUS)
        if target is None:
            return
        target_id = target.get("id")
        if target_id is None:
            return
        self._no_route_set().add(target_id)
        self._unreachable_ids[target_id] = time.monotonic()
        if self._selected_resource_id == target_id:
            self._selected_resource_id = None

    def _select_target_resource(self, snapshot: dict[str, Any], lpx: float, lpy: float) -> dict[str, Any] | None:
        """Return the kept target, or the best allowed node for the route."""
        return self._pick_resource(
            snapshot,
            lpx,
            lpy,
            keep_selected=True,
            report_empty=True,
        )

    def _ticked_tiers(self) -> dict[str, set[int]]:
        """Return the ticked tiers per resource type; a missing type means all tiers."""
        return {
            resource_type: {
                tier for tier, variable in tiers.items() if variable.get()
            }
            for resource_type, tiers in getattr(self, "_tier_vars", {}).items()
        }

    def _ticked_enchants(self) -> set[int]:
        """Return the ticked enchantments; an empty set means every enchantment."""
        return {
            value
            for value, variable in getattr(self, "_enchant_vars", {}).items()
            if variable.get()
        }

    def _display_ticked_enchants(self) -> set[int]:
        """Return the enchantments to draw; an empty set means every enchantment."""
        return {
            value
            for value, variable in getattr(
                self, "_display_enchant_vars", {}
            ).items()
            if variable.get()
        }

    def _display_ticked_tiers(self) -> dict[str, set[int]]:
        """Return the tiers to draw per resource type; a missing type means all."""
        return {
            resource_type: {
                tier for tier, variable in tiers.items() if variable.get()
            }
            for resource_type, tiers in getattr(
                self, "_display_tier_vars", {}
            ).items()
        }

    def _visible_markers(
        self, snapshot: dict[str, Any]
    ) -> dict[str, list[dict[str, Any]]]:
        """Return the markers the map may draw, with the shared node filter.

        The resource list uses the same node filter as the pick: node type,
        tier ticks, enchantment ticks and ``min_node_amount``. The RADAR FILTER
        then hides the extra display choices. The canvas and the overlay both
        read this result, so a hidden marker cannot show in one of them.
        """
        node_resources = self._filtered_node_resources(snapshot)
        shown_resources = list(
            filter_nodes(
                node_resources,
                **self._node_filter_options(
                    apply_min_amount=False, display=True
                ),
            )
        )
        return {
            "objects": (
                list(snapshot.get("objects") or [])
                if self._show_objects.get()
                else []
            ),
            "chests": (
                list(snapshot.get("chests") or [])
                if self._show_chests.get()
                else []
            ),
            "resources": shown_resources if self._show_resources.get() else [],
            "mobs": (
                list(snapshot.get("mobs") or []) if self._show_mobs.get() else []
            ),
            "players": (
                list(snapshot.get("players") or [])
                if self._show_players.get()
                else []
            ),
        }

    def _update_resource_path(self, snapshot: dict[str, Any]) -> None:
        self._remember_death_if_needed(snapshot)
        if getattr(self, "_defense_active", False):
            # The fight or the retreat owns the movement. The route stays off
            # until defense is fully over.
            return
        if self._auto_move_enabled and self._auto_move_phase != "travel":
            self._update_gathering(snapshot)
            return

        if not self._path_to_resource.get():
            self._target_resource = None
            self._walk_point = None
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
        if getattr(self, "_walk_point", None) is not None:
            # A clicked point replaces node choice for this one trip.
            target = self._point_target()
        else:
            target = self._resume_defense_node(snapshot)
            if target is None:
                target = self._select_target_resource(snapshot, lpx, lpy)
        if (
            target is not None
            and target.get("kind") != "point"
            and not self._target_node_visible(
                target,
                snapshot,
                # The saved defense node was already being gathered: finish it
                # even below the pick limit.
                apply_min_amount=target.get("id")
                != getattr(self, "_defense_resume_node_id", None),
            )
        ):
            target = None
            self._defense_resume_node_id = None
        if target is None:
            self._logged_target_id = None
        else:
            self._log_target_once(target)
        self._target_resource = target
        if target is None:
            self._waypoints = []
            self._route_direct = False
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
        goal_cell = (int(math.floor(goal_grid_float[0])), int(math.floor(goal_grid_float[1])))

        cell_size = self._cell_size()
        target_x = float(target.get("x", 0.0))
        target_y = float(target.get("y", 0.0))
        target_distance = math.hypot(target_x - lpx, target_y - lpy)
        close_distance = FINAL_APPROACH_CELLS * cell_size

        avoid_mobs = self._avoid_mobs_on()
        mob_positions = self._mob_grid_positions(snapshot) if avoid_mobs else []
        mob_signature: tuple[GridPoint, ...] | None = None
        mob_repath_due = False
        repath_now = time.monotonic()
        if avoid_mobs:
            route_cells = list(self._waypoints) or [
                (int(math.floor(start_grid[0])), int(math.floor(start_grid[1]))),
                goal_cell,
            ]
            mob_signature = self._mob_route_signature(mob_positions, route_cells)
            last_mob_repath = getattr(self, "_route_mob_repath_at", None)
            if (
                mob_signature != getattr(self, "_route_mob_signature", None)
                and (
                    last_mob_repath is None
                    or repath_now - last_mob_repath >= MOB_REPATH_SECONDS
                )
            ):
                mob_repath_due = True
        need_repath = (
            self._path_goal_grid != goal_cell
            or (
                not self._waypoints
                and not self._route_is_direct()
                and not self._path_arrived
                and not self._path_unreachable
                and not self._final_approach_active
            )
            or (
                bool(self._waypoints)
                and math.hypot(self._waypoints[0][0] - start_grid[0], self._waypoints[0][1] - start_grid[1]) > 8.0
            )
            or mob_repath_due
        )
        if need_repath:
            self._path_goal_grid = goal_cell
            self._final_approach_active = False
            self._approach_started_at = None
            self._route_direct = False
            self._waypoints = []
            if avoid_mobs:
                self._route_mob_signature = mob_signature
                if mob_repath_due:
                    self._route_mob_repath_at = repath_now
            if self._mask_is_missing():
                # No height mask for this zone: the route is the straight line.
                self._route_direct = True
                self._path_unreachable = False
                if not self._mask_notice_shown:
                    self._mask_notice_shown = True
                    self.set_status(NO_MASK_STATUS)
            else:
                cells = self._route_cells(
                    start_grid,
                    goal_grid_float,
                    penalties=self._mob_penalty_cells(snapshot),
                )
                if cells is None:
                    # No walkable route: do not walk, and skip the node.
                    self._path_unreachable = True
                    self._mark_no_route(target)
                else:
                    self._waypoints = list(cells)
                    self._path_unreachable = False
                    if avoid_mobs:
                        self._route_mob_signature = self._mob_route_signature(
                            mob_positions, list(cells)
                        )

        if not self._waypoints and not self._route_is_direct() and not self._final_approach_active:
            self._active_dirs = []
            self._active_speed = 1.0
            self._path_arrived = False
        else:
            world_waypoints: list[tuple[float, float]] = []
            if self._route_is_direct():
                world_waypoints = [(target_x, target_y)]
                self._final_approach_active = True
            else:
                world_waypoints = [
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
            # Aim the last leg at the node itself, but only when that straight
            # leg stays on walkable ground. Arrival is then measured to the
            # node, so the character stops inside the gather reach. A stop
            # within the arrival radius of the last path cell can sit outside
            # the reach of the node, and a gather press from there does nothing.
            anchor = world_waypoints[-1] if world_waypoints else (lpx, lpy)
            if (
                not self._route_is_direct()
                and target_distance > ARRIVAL_RADIUS_CELLS * cell_size
                and self._segment_is_walkable(anchor, (target_x, target_y))
            ):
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
                    if target_distance <= self._gather_reach():
                        # Blocked by an obstacle inside the reach: gather from here.
                        arrived = True
                        dirs = []
                        self._waypoints = []
                    else:
                        # Blocked outside the reach: the gather key cannot work
                        # from here. Drop this node and try the next one.
                        self._unreachable_ids[target.get("id")] = now
                        self._selected_resource_id = None
                        self._waypoints = []
                        self._route_direct = False
                        self._path_goal_grid = None
                        self._approach_started_at = None
                        dirs = []
                        self.set_status(
                            f"Auto movement: skipping {_resource_label(target)}: "
                            f"blocked at {target_distance:.1f} from the node, "
                            f"gather reach {self._gather_reach():.1f}"
                        )
            else:
                self._approach_started_at = None

            self._active_dirs = dirs
            self._active_speed = 0.0 if arrived else speed
            self._path_arrived = arrived

        self._track_progress(lpx, lpy, target)
        if self._on_movement_step is not None:
            self._on_movement_step(list(self._active_dirs), dict(target), self._path_arrived)
        if self._auto_move_enabled and self._path_arrived and target is not None:
            self._on_target_arrived(snapshot, target)

    def _track_progress(self, lpx: float, lpy: float, target: dict[str, Any] | None) -> None:
        """Skip a resource when the character stops moving toward it.

        The game can block a route that the height mask calls open, and the
        character then pushes against the obstacle forever. When the position does
        not change for ``NO_PROGRESS_SECONDS``, gather from here if the target is
        in reach, otherwise drop the target and try the next resource.
        """
        if not self._auto_move_enabled or target is None or not self._active_dirs:
            self._progress_target_id = None
            self._last_progress_position = None
            self._last_progress_at = None
            return
        target_id = target.get("id")
        now = time.monotonic()
        if self._progress_target_id != target_id:
            self._progress_target_id = target_id
            self._last_progress_position = (lpx, lpy)
            self._last_progress_at = now
            return
        last = self._last_progress_position
        if last is None or self._last_progress_at is None:
            self._last_progress_position = (lpx, lpy)
            self._last_progress_at = now
            return
        moved = math.hypot(lpx - last[0], lpy - last[1])
        if moved > NO_PROGRESS_EPSILON_CELLS * self._cell_size():
            self._last_progress_position = (lpx, lpy)
            self._last_progress_at = now
            return
        if now - self._last_progress_at < NO_PROGRESS_SECONDS:
            return

        target_distance = math.hypot(
            float(target.get("x", 0.0)) - lpx, float(target.get("y", 0.0)) - lpy
        )
        if target_distance <= self._gather_reach():
            self._path_arrived = True
            self._active_dirs = []
            self._active_speed = 0.0
        elif target.get("kind") == "point":
            self._log("walk point failed", _resource_label(target))
            self._stop_auto_move("Could not reach the clicked point", error=False)
        else:
            self._unreachable_ids[target_id] = time.monotonic()
            self._selected_resource_id = None
            self._waypoints = []
            self._route_direct = False
            self._path_goal_grid = None
            self._active_dirs = []
            self._active_speed = 1.0
            self.set_status(f"Auto movement: skipping {_resource_label(target)} (no progress)")
        self._progress_target_id = None
        self._last_progress_position = None
        self._last_progress_at = None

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
        self._canvas_has_player = False
        self._draw_map_background(transform)
        self._draw_grid(transform)
        cx, cy = transform.radar_center
        self._canvas.create_oval(
            cx - 10, cy - 10, cx + 10, cy + 10, outline=blend_hex(MAP_BG_HEX, ACCENT, 0.35), width=1
        )
        self._canvas.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=ACCENT, outline="")
        self._draw_hud()
        parts = [part for part in (self._auto_move_status_text(), status_override) if part]
        if parts:
            self._status_var.set(" | ".join(parts))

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
        self._canvas.create_polygon(*flat, fill="", outline="#2A2830")
        cx, cy = transform.radar_center
        self._canvas.create_line(cx - 14, cy, cx + 14, cy, fill="#3A3842")
        self._canvas.create_line(cx, cy - 14, cx, cy + 14, fill="#3A3842")

    def _draw_resource_path(self, transform: DrawImageMapTransform, lpx: float, lpy: float) -> None:
        if not self._path_to_resource.get():
            return
        target = self._target_resource
        if target is not None:
            tx, ty = transform.world_to_screen(float(target.get("x", 0.0)), float(target.get("y", 0.0)))
            self._canvas.create_oval(tx - 12, ty - 12, tx + 12, ty + 12, outline="#4A0D5C", width=4)
            self._canvas.create_oval(tx - 9, ty - 9, tx + 9, ty + 9, outline=ACCENT, width=2)
            self._canvas.create_oval(tx - 2, ty - 2, tx + 2, ty + 2, fill=ACCENT_BRIGHT, outline="")

        draw_route_line(self._canvas, transform, self._route_points(lpx, lpy))

    def _auto_move_status_text(self) -> str:
        """Return the auto move phase and target for the status bar, or ``""``."""
        if not self._auto_move_enabled:
            return ""
        phase = {
            "gathering": "gathering",
            "post_gather": "post-gather",
        }.get(self._auto_move_phase, "travel")
        target = self._gather_target if phase != "travel" else self._target_resource
        if target is None:
            return f"Auto: {phase}"
        return f"Auto: {phase} · {_resource_label(target)}"

    def _route_points(self, lpx: float, lpy: float) -> list[tuple[float, float]]:
        """Return the route line in world units: the player, then the waypoints."""
        if self._route_is_direct():
            target = getattr(self, "_target_resource", None)
            if target is None:
                return []
            return [(lpx, lpy), (float(target.get("x", 0.0)), float(target.get("y", 0.0)))]
        if not self._waypoints or self._grid_width <= 0 or self._grid_height <= 0:
            return []
        return [(lpx, lpy), *self._world_waypoints()]

    def _world_waypoints(self) -> list[tuple[float, float]]:
        """Return the remaining route cells in world units."""
        bounds = self._map_alignment.active_bounds
        return [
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

    def _next_target_line(self, snapshot: dict[str, Any]) -> str:
        """Return the walk distance and time to the target, or empty text."""
        if not self._auto_move_enabled or self._auto_move_phase != "travel":
            return ""
        target = self._target_resource
        local_player = snapshot.get("localPlayer") or {}
        if target is None or "x" not in local_player or "y" not in local_player:
            return ""
        if self._path_arrived or self._path_unreachable:
            return ""
        start = (float(local_player.get("x", 0.0)), float(local_player.get("y", 0.0)))
        end = (float(target.get("x", 0.0)), float(target.get("y", 0.0)))
        points = self._world_waypoints()
        if not points or math.hypot(points[-1][0] - end[0], points[-1][1] - end[1]) > 1e-6:
            points = [*points, end]
        distance = _route_length(start, points)
        if getattr(self, "_walk_point", None) is not None:
            return _walk_point_text(end[0], end[1], distance)
        return _walk_estimate_text(_resource_label(target), distance)

    def _draw_hud(self) -> None:
        """Draw the floating path readout in the top-left corner of the map."""
        if not self._path_to_resource.get():
            return
        target = self._target_resource
        if target is None:
            text = "AWAITING RESOURCE  ·  PATH IDLE"
            color = TEXT_FAINT
        elif self._path_arrived:
            text = f"PATH LOCKED  ·  {_resource_label(target).upper()}  ·  ARRIVED"
            color = ACCENT_BRIGHT
        elif self._path_unreachable:
            text = f"PATH LOST  ·  {_resource_label(target).upper()}  ·  NO ROUTE"
            color = DANGER
        else:
            move_str = " + ".join(direction.upper() for direction in self._active_dirs) or "HOLD"
            text = (
                f"TARGET {_resource_label(target).upper()}  ·  MOVE {move_str}"
                f"  ·  {len(self._waypoints)} WP"
            )
            color = ACCENT
        label = self._canvas.create_text(
            22,
            20,
            text=text,
            fill=color,
            anchor=tk.NW,
            font=("Consolas", 10, "bold"),
        )
        box = self._canvas.bbox(label)
        if box is not None:
            plate = self._canvas.create_polygon(
                *_rounded_rect_points(
                    box[0] - 12, box[1] - 8, box[2] + 12, box[3] + 8, RADIUS_SM
                ),
                fill="#0A080D",
                outline=BORDER_SOFT,
                width=1,
            )
            self._canvas.tag_lower(plate, label)

    def _draw_loot(self, snapshot: dict[str, Any], width: int, height: int) -> None:
        """Draw the inventory pickups in the bottom-right corner of the map."""
        inventory = snapshot.get("inventory") or []
        rows = inventory[:5]
        x = width - 18
        y = height - 18
        texts: list[int] = []
        if rows:
            for entry in reversed(rows):
                label = (
                    f"{_inventory_label(entry, self._item_names)}  x{int(entry.get('amount', 0))}"
                )
                texts.append(
                    self._canvas.create_text(
                        x, y, text=label, anchor=tk.SE, fill=TEXT_DIM, font=("Consolas", 10)
                    )
                )
                y -= 17
            title_text = f"LOOT  {len(inventory)} ITEM{'S' if len(inventory) != 1 else ''}"
        else:
            title_text = "LOOT"
            texts.append(
                self._canvas.create_text(
                    x, y, text="no pickups yet", anchor=tk.SE, fill=TEXT_FAINT, font=("Consolas", 9)
                )
            )
            y -= 17
        title = self._canvas.create_text(
            x, y, text=title_text, anchor=tk.SE, fill=TEXT_FAINT, font=FONT_SECTION
        )
        box: tuple[float, float, float, float] | None = None
        for item in [*texts, title]:
            bounds = self._canvas.bbox(item)
            if bounds is None:
                continue
            box = (
                bounds
                if box is None
                else (
                    min(box[0], bounds[0]),
                    min(box[1], bounds[1]),
                    max(box[2], bounds[2]),
                    max(box[3], bounds[3]),
                )
            )
        if box is None:
            return
        self._canvas.create_polygon(
            *_rounded_rect_points(
                box[0] - 12, box[1] - 8, box[2] + 12, box[3] + 8, RADIUS_MD
            ),
            fill="#0A080D",
            outline=BORDER_SOFT,
            width=1,
        )
        for item in [*texts, title]:
            self._canvas.tag_raise(item)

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
        visible = self._visible_markers(snapshot)
        buckets = (
            (visible["objects"], COLOR_OBJECT, "triangle", _object_label),
            (visible["chests"], COLOR_CHEST, "diamond", _chest_label),
            (visible["resources"], COLOR_RESOURCE, "square", _resource_label),
            (visible["mobs"], COLOR_MOB, "circle", _mob_label),
            (visible["players"], COLOR_PLAYER, "circle", _player_label),
        )
        for items, color, shape, label_fn in buckets:
            for item in items:
                sx, sy = transform.world_to_screen(float(item.get("x", 0.0)), float(item.get("y", 0.0)))
                if not (-40 <= sx <= width + 40 and -40 <= sy <= height + 40):
                    continue
                self._draw_marker(sx, sy, color=color, shape=shape)
                if show_labels:
                    text = label_fn(item)
                    if text:
                        self._canvas.create_text(
                            sx + 8,
                            sy - 8,
                            text=text,
                            fill=color,
                            anchor=tk.SW,
                            font=("Consolas", 8),
                        )

        lsx, lsy = transform.world_to_screen(lx, ly)
        under_attack = bool(local_player.get("underAttack"))
        self._canvas.create_oval(
            lsx - 9, lsy - 9, lsx + 9, lsy + 9, outline=ACCENT, width=1, tags="player_halo"
        )
        if under_attack:
            self._canvas.create_oval(lsx - 13, lsy - 13, lsx + 13, lsy + 13, outline="#4C0519", width=4)
            self._canvas.create_oval(lsx - 11, lsy - 11, lsx + 11, lsy + 11, outline=DANGER, width=2.5)
            self._canvas.create_text(
                width - 16,
                16,
                text="UNDER ATTACK",
                fill=DANGER,
                anchor=tk.NE,
                font=("Consolas", 11, "bold"),
            )
        self._canvas.create_oval(
            lsx - 5, lsy - 5, lsx + 5, lsy + 5, fill=ACCENT, outline="#FDF4FF", width=1.5
        )
        self._canvas_has_player = True
        self._draw_hud()
        self._draw_loot(snapshot, width, height)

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
            f"O:{len(snapshot.get('objects') or [])} "
            f"L:{len(snapshot.get('inventory') or [])}"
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
        walk_text = self._next_target_line(snapshot)
        if walk_text:
            status = f"{walk_text} | {status}"
        auto_text = self._auto_move_status_text()
        if auto_text:
            status = f"{auto_text} | {status}"
        self._status_var.set(status)

    def _draw_marker(self, sx: float, sy: float, *, color: str, shape: str) -> None:
        r = 5
        edge = blend_hex(color, "#FFFFFF", 0.3)
        self._canvas.create_oval(
            sx - r - 2, sy - r - 2, sx + r + 2, sy + r + 2, fill="#0A080D", outline=""
        )
        if shape == "square":
            self._canvas.create_rectangle(
                sx - r + 1, sy - r + 1, sx + r - 1, sy + r - 1, fill=color, outline=edge, width=1
            )
        elif shape == "diamond":
            self._canvas.create_polygon(
                sx, sy - r, sx + r - 1, sy, sx, sy + r, sx - r + 1, sy, fill=color, outline=edge, width=1
            )
        elif shape == "triangle":
            self._canvas.create_polygon(
                sx, sy - r, sx + r - 1, sy + r - 1, sx - r + 1, sy + r - 1,
                fill=color,
                outline=edge,
                width=1,
            )
        else:
            self._canvas.create_oval(
                sx - r + 1, sy - r + 1, sx + r - 1, sy + r - 1, fill=color, outline=edge, width=1
            )


def _rail_block_defaults() -> dict[str, bool]:
    """Return the open state of every rail block on a first start."""
    return {key: bool(open_by_default) for key, _title, open_by_default in RAIL_BLOCKS}


def _rail_block_state(saved: Any) -> dict[str, bool]:
    """Return the saved open state of each rail block, with safe fallbacks.

    A settings file from before the blocks loads as the defaults. A bad value
    for one block falls back to that block's default alone.
    """
    state = _rail_block_defaults()
    entry = saved.get(RAIL_BLOCKS_SETTING) if isinstance(saved, dict) else None
    if not isinstance(entry, dict):
        return state
    for key in state:
        value = entry.get(key)
        if isinstance(value, bool):
            state[key] = value
    return state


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


def _route_length(
    start: tuple[float, float], points: list[tuple[float, float]]
) -> float:
    """Return the walk length through ``points`` from ``start``, in map units."""
    total = 0.0
    x, y = start
    for px, py in points:
        total += math.hypot(px - x, py - y)
        x, y = px, py
    return total


def _walk_distance_seconds(distance: float) -> tuple[int, int]:
    """Return the walk distance in metres and the time in seconds."""
    metres = int(round(max(0.0, distance)))
    seconds = max(1, int(round(max(0.0, distance) / WALK_UNITS_PER_SECOND)))
    return metres, seconds


def _walk_estimate_text(label: str, distance: float) -> str:
    """Return the status bar text for the walk to a target."""
    metres, seconds = _walk_distance_seconds(distance)
    return f"Next target: {label}, {metres} m, about {seconds} s"


def _walk_point_text(x: float, y: float, distance: float) -> str:
    """Return the status bar text for the walk to a clicked point."""
    metres, seconds = _walk_distance_seconds(distance)
    return (
        f"Walking to point {round(float(x))}, {round(float(y))}, "
        f"{metres} m, about {seconds} s"
    )


def _is_rare_resource(item: dict[str, Any]) -> bool:
    """Return True for a tier 7 or 8 resource node."""
    tier = item.get("tier")
    return isinstance(tier, int) and not isinstance(tier, bool) and tier >= RARE_NODE_MIN_TIER


def _is_boss_mob(item: dict[str, Any]) -> bool:
    """Return True for a mob whose label holds the word ``boss``."""
    label = item.get("label")
    return isinstance(label, str) and "boss" in label.lower()


def _rare_alert_label(item: dict[str, Any]) -> str:
    """Return the map label of a rare node or a boss."""
    if item.get("kind") == "mob":
        return _mob_label(item)
    return _resource_label(item)


def _resource_label(item: dict[str, Any]) -> str:
    if item.get("kind") == "point":
        return (
            f"point {round(float(item.get('x', 0.0)))}, "
            f"{round(float(item.get('y', 0.0)))}"
        )
    name = item.get("type") or f"res#{item.get('id')}"
    if item.get("tier") is not None:
        enchant = item.get("enchantment")
        return f"{name} T{item['tier']}.{enchant}" if enchant else f"{name} T{item['tier']}"
    return str(name)


def _load_item_names(root: Path) -> dict[int, str]:
    """Read the item id to name table next to ``zones.json``."""
    for base in (root, Path(__file__).resolve().parents[2]):
        path = base / "item_names.txt"
        if not path.is_file():
            continue
        names: dict[int, str] = {}
        try:
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    key, _, value = line.partition("\t")
                    value = value.strip()
                    if not value:
                        continue
                    try:
                        names[int(key)] = value
                    except ValueError:
                        continue
        except OSError:
            continue
        if names:
            return names
    return {}


def _mounted_value(snapshot: dict[str, Any]) -> bool | None:
    """Return the mount state of the local player, or None when unknown."""
    local_player = snapshot.get("localPlayer") or {}
    if isinstance(local_player.get("mounted"), bool):
        return local_player["mounted"]
    player_id = local_player.get("id")
    if player_id is None:
        return None
    for player in snapshot.get("players") or []:
        if player.get("id") == player_id:
            mounted = player.get("mounted")
            return mounted if isinstance(mounted, bool) else None
    return None


def _health_value(local_player: dict[str, Any]) -> float | None:
    """Return the health of the local player, or None when unknown."""
    health = local_player.get("health")
    if isinstance(health, bool) or not isinstance(health, (int, float)):
        return None
    return float(health)


def _mob_distance(snapshot: dict[str, Any], mob: dict[str, Any]) -> float | None:
    """Return the distance from the player to ``mob``, or None when unknown."""
    local_player = snapshot.get("localPlayer") or {}
    try:
        return math.hypot(
            float(mob.get("x")) - float(local_player.get("x")),
            float(mob.get("y")) - float(local_player.get("y")),
        )
    except (TypeError, ValueError):
        return None


def _node_amount(snapshot: dict[str, Any], target: dict[str, Any]) -> int | None:
    """Return the charges that the target node still has, if the feed gives them."""
    node: dict[str, Any] | None = None
    target_id = target.get("id")
    for resource in snapshot.get("resources") or []:
        if resource.get("id") == target_id:
            node = resource
            break
    if node is None:
        return None
    for key in ("amount", "size", "charges"):
        value = node.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
    return None


def _inventory_amounts(snapshot: dict[str, Any]) -> dict[int, int]:
    """Return the inventory amount for each item id."""
    amounts: dict[int, int] = {}
    for entry in snapshot.get("inventory") or []:
        item_id = entry.get("itemId")
        if item_id is None:
            continue
        amounts[int(item_id)] = int(entry.get("amount", 0))
    return amounts


def _session_time_text(seconds: float) -> str:
    """Return a session time as ``1 h 12 min``, ``12 min`` or ``42 s``."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes = rest // 60
    if hours:
        return f"{hours} h {minutes} min"
    if minutes:
        return f"{minutes} min"
    return f"{total} s"


def _session_rate_text(items: int, seconds: float) -> str:
    """Return the session item rate, or a dash in the first minute.

    The rate uses the time since the session start, so it does not jump while
    the app is idle or after a long pause between items.
    """
    if seconds < SESSION_RATE_MIN_SECONDS:
        return "—"
    if items <= 0:
        return "0 / h"
    return f"{items * 3600.0 / seconds:,.1f} / h"


def _whole_number(value: Any, fallback: int | None) -> int | None:
    """Return a whole number from a saved value, or the fallback."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    if not math.isfinite(float(value)):
        return fallback
    return int(round(float(value)))


def _safe_window_geometry(
    saved: Any,
    screen_width: int,
    screen_height: int,
    default_width: int,
    default_height: int,
) -> tuple[int, int, int | None, int | None]:
    """Return a window size and position that always fit the screen.

    A saved size below the window minimum or above the screen is corrected. A
    missing size uses the default. A position that would put the window off the
    screen is pulled back onto it. The position is ``None`` when it was not
    saved, so the window keeps its usual place.
    """
    data = saved if isinstance(saved, dict) else {}
    width = _whole_number(data.get("width"), default_width)
    height = _whole_number(data.get("height"), default_height)
    if width is None:
        width = default_width
    if height is None:
        height = default_height
    width = max(WINDOW_MIN_WIDTH, min(int(screen_width), width))
    height = max(WINDOW_MIN_HEIGHT, min(int(screen_height), height))
    pos_x = _whole_number(data.get("x"), None)
    pos_y = _whole_number(data.get("y"), None)
    if pos_x is None or pos_y is None:
        return width, height, None, None
    max_x = max(0, int(screen_width) - width)
    max_y = max(0, int(screen_height) - height)
    return width, height, max(0, min(max_x, pos_x)), max(0, min(max_y, pos_y))


def _preset_name(value: Any) -> str:
    """Return a trimmed preset name, or ``""`` for a bad name."""
    if not isinstance(value, str):
        return ""
    return value.strip()


def _presets_from_settings(saved: Any) -> dict[str, dict[str, Any]]:
    """Return the saved combat presets, with bad entries dropped."""
    presets: dict[str, dict[str, Any]] = {}
    if not isinstance(saved, dict):
        return presets
    for raw_name, values in saved.items():
        name = _preset_name(raw_name)
        if not name or len(name) > PRESET_NAME_MAX_LENGTH or not isinstance(values, dict):
            continue
        presets[name] = values
        if len(presets) >= MAX_PRESETS:
            break
    return presets


def _volume_percent_text(value: Any) -> str:
    """Return an alert volume as a whole percent, for example ``60%``."""
    return f"{clamp_volume(value)}%"


def _zoom_percent_text(value: Any) -> str:
    """Return a zoom factor as a whole percent, for example ``150%``."""
    try:
        percent = round(float(value) * 100)
    except (TypeError, ValueError):
        return "100%"
    return f"{percent}%"


def _inventory_label(entry: dict[str, Any], names: dict[int, str]) -> str:
    name = entry.get("name")
    if isinstance(name, str) and name:
        return name
    item_id = entry.get("itemId")
    if isinstance(item_id, int) and item_id in names:
        return names[item_id]
    return f"item {item_id}" if item_id is not None else "item"


def _item_family(label: str) -> str | None:
    for part in label.upper().split("_"):
        name = part.lower()
        if name in RESOURCE_TYPES:
            return name
    return None


def _item_resource_type(label: str) -> str | None:
    """Return the resource type of an item name; ``T5_WOOD`` is a log."""
    family = _item_family(label)
    if family is not None:
        return family
    # The game names a log item WOOD, while the radar calls the node type log.
    for part in label.upper().split("_"):
        if part.lower() == "wood":
            return "log"
    return None


def _item_tier(label: str) -> str:
    head = label.upper().split("_")[0]
    if len(head) == 2 and head[0] == "T" and head[1].isdigit():
        return head
    return "—"


def _share_bar(share: float) -> str:
    filled = max(0, min(12, round(share * 12)))
    return "━" * filled + "─" * (12 - filled) + f"   {share * 100:.0f}%"


def _chest_label(item: dict[str, Any]) -> str:
    name = item.get("type") or "chest"
    if item.get("rarity") is not None:
        return f"{name} r{item['rarity']}"
    return str(name)


def _object_label(item: dict[str, Any]) -> str:
    kind = item.get("kind") or "obj"
    obj_type = item.get("type")
    return f"{kind}:{obj_type}" if obj_type else str(kind)

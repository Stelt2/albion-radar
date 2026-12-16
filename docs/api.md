# API reference

Signatures and short contracts for every public name. Constants are in
[configuration.md](configuration.md); behaviour is in the module pages.

## Package root `ass_radar`

```python
from ass_radar import RadarEvent, RadarEventBus, RuntimeSource, Subscription
__version__  # "0.3.3"
```

`__all__ = ["__version__", "RadarEvent", "RadarEventBus", "RuntimeSource", "Subscription"]`.

## `ass_radar.events`

```python
class RuntimeSource(str, Enum):
    CAPTURE, RELAY, REPLAY, UNKNOWN
    @classmethod
    def normalize(cls, value: object) -> "RuntimeSource"

@dataclass(frozen=True)
class RadarEvent:
    kind: str
    code: int
    parameters: dict[int | str, Any] = {}
    source: str = "unknown"
    raw: bytes | None = None
    metadata: dict[str, Any] = {}
    runtime_source: RuntimeSource = RuntimeSource.UNKNOWN

class Subscription:
    def unsubscribe(self) -> None

class RadarEventBus:
    def __init__(self, *, clock_ms: Callable[[], int] | None = None)
    @property
    def event_path_stats(self) -> EventPathStats
    def event_path_snapshot(self) -> EventPathSnapshot
    def reset_event_path_source(self, source: RuntimeSource | str) -> int
    def subscribe(self, callback: Callable[[RadarEvent], None]) -> Subscription
    def unsubscribe(self, callback: Callable[[RadarEvent], None]) -> None
    def publish(self, event: RadarEvent) -> None
```

`EventCallback = Callable[[RadarEvent], None]`.

## `ass_radar.event_path_stats`

```python
@dataclass(frozen=True)
class EventPathSnapshot:
    revision: int
    total_published: int
    counts_by_source: dict[str, int]
    last_published_ms: int | None
    last_reset_source: str | None
    last_reset_ms: int | None

class EventPathStats:
    def __init__(self, *, clock_ms: Callable[[], int] | None = None)
    def record_published(self, event: RadarEvent) -> None
    def reset_source(self, source: RuntimeSource | str) -> int
    def snapshot(self) -> EventPathSnapshot
```

## `ass_radar.product_events`

```python
RadarEventKind = Literal["event", "request", "response"]
ProductEventSetName = Literal["radar-core", "dungeon-intel", "relay", "evidence"]

@dataclass(frozen=True, order=True, slots=True)
class EventRoute:
    kind: RadarEventKind
    code: int

@dataclass(frozen=True, slots=True)
class RouteResolution:
    observed: EventRoute
    routed: EventRoute
    from_parameter: bool

def resolve_event_route(*, kind: object, observed_code: object, parameters: object) -> RouteResolution | None
def resolve_radar_event_route(event: RadarEvent) -> RouteResolution | None
def get_product_event_routes(name: object) -> frozenset[EventRoute]
def event_parts_in_product_set(*, kind, observed_code, parameters, event_set) -> bool
def radar_event_in_product_set(event: RadarEvent, event_set: object) -> bool
def is_valid_product_event_set(name: object) -> bool
```

Module constants: `RADAR_CORE_ROUTES`, `DUNGEON_INTEL_ROUTES`,
`OPENRADAR_REGISTRY_ONLY_ROUTES`, `RELAY_ROUTES`, `EVIDENCE_ROUTES`,
`POSITION_SENSITIVE_ROUTES`, `DIAGNOSTIC_ONLY_ROUTES`,
`FIXTURE_SENSITIVE_ROUTES`, `PRODUCT_EVENT_SET_NAMES`, `PRODUCT_EVENT_SETS`.

Named codes: `EVENT_LEAVE=1`, `EVENT_MOVE=3`, `EVENT_HEALTH_UPDATE=6`,
`EVENT_HEALTH_UPDATES=7`, `EVENT_INVENTORY_PUT_ITEM=26`,
`EVENT_INVENTORY_DELETE_ITEM=27`, `EVENT_NEW_CHARACTER=29`,
`EVENT_NEW_EQUIPMENT_ITEM=30`, `EVENT_NEW_SIMPLE_ITEM=32`,
`EVENT_NEW_SIMPLE_HARVESTABLE_OBJECT_LIST=39`,
`EVENT_NEW_HARVESTABLE_OBJECT=40`, `EVENT_HARVESTABLE_CHANGE_STATE=46`,
`EVENT_MOB_CHANGE_STATE=47`, `EVENT_HARVEST_FINISHED=61`,
`EVENT_CHARACTER_EQUIPMENT_CHANGED=90`, `EVENT_REGENERATION_HEALTH_CHANGED=91`,
`EVENT_NEW_MOB=123`, `EVENT_MOUNTED=211`, `EVENT_LOCAL_TREASURES_UPDATE=285`,
`EVENT_NEW_RANDOM_DUNGEON_EXIT=325`, `EVENT_FISHING_FINISHED=358`,
`EVENT_NEW_FISHING_ZONE_OBJECT=361`, `EVENT_CHANGE_FLAGGING_FINISHED=365`,
`EVENT_NEW_LOOT_CHEST=393`, `EVENT_LOOT_CHEST_OPENED=395`,
`EVENT_NEW_MISTS_IMMEDIATE_RETURN_EXIT=520`,
`EVENT_MISTS_PLAYER_JOINED_INFO=521`, `EVENT_NEW_MISTS_STATIC_ENTRANCE=522`,
`EVENT_NEW_MISTS_OPEN_WORLD_EXIT=523`, `EVENT_NEW_MISTS_WISP_SPAWN=525`,
`EVENT_MISTS_ENTRANCE_DATA_CHANGED=531`, `EVENT_NEW_CAGED_OBJECT=532`,
`EVENT_CAGED_OBJECT_STATE_UPDATED=533`, `EVENT_NEW_HUNT_TRACK=558`,
`EVENT_HUNT_QUEST_MISSION_PROGRESS_UPDATE=560`,
`EVENT_HELL_DUNGEONS_PLAYER_JOINED_INFO=620`, `OP_JOIN=2`, `OP_MOVE=22`,
`OP_CHANGE_CLUSTER=41`, `OP_GET_CHARACTER_EQUIPMENT=143`,
`OP_MISTS_USE_STATIC_ENTRANCE=473`.

## `ass_radar.player_positions`

```python
MAX_ABSOLUTE_PLAYER_POSITION = 100000.0
TRUSTED_PLAYER_POSITION_SOURCES = frozenset({
    "local_relay_xor", "local_relay_decrypted", "vps_relay_xor", "vps_relay_decrypted"})
TRUSTED_PLAYER_SPAWN_POSITION_SOURCES = frozenset({"vps_relay_xor", "local_relay_xor"})

def is_trusted_player_position_source(value: object) -> bool
def is_trusted_player_spawn_position_source(value: object) -> bool
def is_plausible_player_position(x: object, y: object) -> bool
```

## `ass_radar.photon.types`

```python
class ByteArray(bytes):
    def __new__(cls, value: bytes | bytearray | list[int] | tuple[int, ...] = b"") -> "ByteArray"
    def to_json_value(self) -> dict[str, Any]   # {"type": "Buffer", "data": [int, ...]}

Buffer = ByteArray

@dataclass
class EventData:
    code: int
    parameters: dict[int, Any]

@dataclass
class OperationRequest:
    operation_code: int
    parameters: dict[int, Any]

@dataclass
class OperationResponse:
    operation_code: int
    return_code: int
    debug_message: str = ""
    parameters: dict[int, Any]
```

## `ass_radar.photon.deserializer`

```python
class PhotonDecodeError(ValueError):
    def __init__(self, message: str, *, code: str | None = None)

@dataclass(frozen=True)
class PhotonDecodeLimits:
    max_message_bytes: int = 1048576
    max_values: int = 4096
    max_depth: int = 64

LIVE_DECODE_LIMITS = PhotonDecodeLimits()

def deserialize_event(data, limits=None) -> EventData
def deserialize_request(data, limits=None) -> OperationRequest
def deserialize_response(data, limits=None) -> OperationResponse
def deserialize_event_live(data) -> EventData
def deserialize_request_live(data) -> OperationRequest
def deserialize_response_live(data) -> OperationResponse
def deserialize_event_strict(data, limits=None) -> EventData
def deserialize_request_strict(data, limits=None) -> OperationRequest
def deserialize_response_strict(data, limits=None) -> OperationResponse
def deserialize_value(reader, type_code: int, *, depth: int = 0) -> Any
def to_jsonable(value) -> Any
def is_finite_float(value) -> bool
```

Readers: `read_compressed_uint32`, `read_compressed_uint64`,
`read_compressed_int32`, `read_compressed_int64`, `read_int16`, `read_uint16`,
`read_float32`, `read_float64`, `read_string`. Each takes a reader object.

## `ass_radar.photon.events`

```python
EVENT_MOVE = 3
def post_process_event(event: EventData | None) -> None
def post_process_request(request: OperationRequest | None) -> None
def post_process_response(response: OperationResponse | None) -> None
```

## `ass_radar.photon.packet`

```python
class PhotonParser:
    def __init__(self, on_event=None, on_request=None, on_response=None,
                 on_encrypted=None, on_parse_error=None, on_frame=None,
                 on_raw_message=None, can_reserve_fragment=None,
                 should_abort=None)
    def receive_packet(self, payload: bytes) -> bool
    def finalize(self) -> bool

    feed = receive_packet
    feed_one = receive_packet
    parse_fragment = receive_packet
    handle_reliable = receive_packet
```

Names: `PHOTON_HEADER_LENGTH`, `COMMAND_HEADER_LENGTH`, `FRAGMENT_HEADER_LENGTH`,
`MAX_FRAGMENT_COUNT`, `MAX_REASSEMBLED_MESSAGE_SIZE`, `MAX_PENDING_SEGMENTS`,
`MAX_PENDING_SEGMENT_BYTES`, `PHOTON_INIT_MAGIC`, `ENCRYPTED_MESSAGE_TYPES`,
`MSG_REQUEST`, `MSG_RESPONSE`, `MSG_EVENT`, `MSG_RESPONSE_ALT`,
`MSG_ENCRYPTED_REQUEST`, `MSG_ENCRYPTED_RESPONSE`, `MSG_ENCRYPTED_EVENT`,
command codes `ACK`, `CONNECT`, `VERIFY_CONNECT`, `DISCONNECT`, `PING`,
`SEND_RELIABLE`, `SEND_UNRELIABLE`, `SEND_FRAGMENT`, `SEND_UNSEQUENCED`,
`FETCH_SERVER_TIMESTAMP`.

## `ass_radar.photon.keysync`

```python
CURRENT_KEY_SYNC_EVENT_CODE = 602
KEY_SYNC_EVENT_CODES = frozenset({600, 602})
def is_key_sync_event_code(value: object) -> bool
```

## `ass_radar.photon.encrypted`

```python
@dataclass
class EncryptedMessageTarget:
    message_type: int
    encrypted_payload_offset: int
    encrypted_payload_length: int
    command_index: int
    command_offset: int
    command_length: int
    @property
    def encrypted_payload_slice(self) -> slice

@dataclass
class EncryptedTranslationResult:
    payload: bytes
    translated: bool
    events: tuple[dict, ...]

@dataclass
class ReliablePayloadTranslationResult:
    payload: bytes
    translated: bool
    events: tuple[dict, ...]

@dataclass
class KeySyncExtraction:
    xor_code: bytes
    safe_summary: dict

def find_encrypted_message_targets(payload: bytes) -> list[EncryptedMessageTarget]
def translate_encrypted_messages(payload, *, source_key, target_key, direction,
    on_key_sync=None, on_decrypted_payload=None) -> EncryptedTranslationResult
def translate_encrypted_reliable_payload(payload, *, source_key, target_key,
    direction, event_context=None, on_key_sync=None,
    on_decrypted_payload=None) -> ReliablePayloadTranslationResult
def probe_decrypted_payload(payload, *, outer_message_type: int) -> dict
def extract_key_sync_codes(payload, *, outer_message_type: int) -> list[KeySyncExtraction]
```

`AES_BLOCK_SIZE = 16`. A key must be 32 bytes.

## `ass_radar.photon.dh`

```python
MODP_768_PRIME_HEX, MODP_768_PRIME, MODP_768_BYTE_LENGTH = 96
ALBION_DH_GENERATOR = 22

@dataclass(frozen=True)
class PublicValueValidation:
    valid: bool
    reason: str
    bit_length: int

@dataclass(frozen=True)
class SplitHandshakeSimulation:
    public_for_client: bytes
    public_for_server: bytes
    client_side_secret: bytes
    server_side_secret: bytes
    client_side_aes_key: bytes
    server_side_aes_key: bytes

def public_from_private(private_value: int, *, generator: int = ALBION_DH_GENERATOR) -> bytes
def shared_secret_from_public(public_value: bytes, private_value: int) -> bytes
def derive_aes_key(shared_secret: bytes) -> bytes
def validate_public_value(public_value: bytes) -> PublicValueValidation
def simulate_split_handshake(*, observed_client_public, observed_server_public,
    proxy_client_side_private, proxy_server_side_private) -> SplitHandshakeSimulation
```

## `ass_radar.photon.rewrite`

```python
CMD_SEND_RELIABLE = 6
CMD_SEND_UNRELIABLE = 7

@dataclass(frozen=True)
class PublicValueTarget:
    message_type: int
    offset: int
    length: int

@dataclass(frozen=True)
class PublicValueRewrite:
    payload: bytes
    target: PublicValueTarget | None
    original_payload_sha256: str
    rewritten_payload_sha256: str

def find_public_value_target(payload, *, expected_message_type=None) -> PublicValueTarget | None
def rewrite_public_value(payload, replacement_public_value, *,
    expected_message_type=None) -> PublicValueRewrite
```

## `ass_radar.photon.split_dh`

```python
@dataclass(frozen=True)
class SplitDhProcessResult:
    payload: bytes
    rewritten: bool
    event: dict | None
    delayed: bool
    extra_payloads: tuple[bytes, ...]
    additional_events: tuple[dict, ...]
    transport_stream_lost: bool
    @property
    def output_payloads(self) -> tuple[bytes, ...]
    @property
    def events(self) -> tuple[dict, ...]

class SplitDhSession:
    def __init__(self, *, proxy_client_side_private=None,
                 proxy_server_side_private=None, on_key_sync=None,
                 on_decrypted_payload=None)
    def process_packet(self, *, direction: str, payload: bytes) -> SplitDhProcessResult
    process_packets = process_packet
    def finalize(self) -> bool
```

Attributes: `public_for_client`, `public_for_server`, `observed_client_public`,
`observed_server_public`, `client_side_aes_key`, `server_side_aes_key`.

## `ass_radar.relay.udp_proxy`

```python
OutputMode = Literal["human", "snapshot", "raw"]

def item_event_logger(path: pathlib.Path) -> Callable[[dict[str, Any]], None]
def format_snapshot_human(snapshot: dict[str, Any]) -> str

class UdpRelay(asyncio.DatagramProtocol):
    def __init__(self, upstream_host: str | None, upstream_port: int,
                 idle_timeout: float = 120.0, *, output_mode: OutputMode = "human",
                 catalog_json: str | None = None, verbose: bool = False,
                 on_snapshot=None, resolve_upstream=None,
                 on_session_closed=None, event_hook=None)
    @property
    def upstream_source_ports(self) -> frozenset[int]
    def close(self) -> None

async def serve_udp_relay(*, upstream_host=None, upstream_port=5056,
    listen_host="0.0.0.0", listen_port=5056, idle_timeout=120.0,
    transparent=False, output_mode="human", catalog_json=None, verbose=False,
    on_snapshot=None, stop_event=None, on_loop_ready=None, event_hook=None) -> None

def main() -> None
```

## `ass_radar.relay.processor`

```python
RelayEventCallback = Callable[[dict[str, Any]], None]
RelayDiagnosticCallback = Callable[[dict[str, Any]], None]
RelayFragmentReservationCallback = Callable[[str, int], bool]
RelayFragmentLifecycleCallback = Callable[[str, dict[str, Any]], None]

class RelayPhotonTransportDesync(RuntimeError)

class RelayPhotonCryptoTransport:
    def __init__(self, *, on_decrypted_payload, on_diagnostic=None,
                 strict_transport=False)
    @property
    def transport_was_rewritten(self) -> bool
    def process_packets(self, *, direction: str, payload: bytes) -> list[bytes]
    def finalize(self) -> bool

class RelayRadarExtractor:
    def __init__(self, *, on_event, on_diagnostic=None,
                 publish_undecoded_move_events=True,
                 publish_bridge_diagnostics=True, event_source="vps_relay",
                 can_reserve_fragment=None, on_fragment_lifecycle=None)
    def handle_decrypted_payload(self, payload: bytes, *,
        outer_message_type: int, direction: str) -> None
    def observe_plain_payload(self, *, direction: str, payload: bytes) -> None
    def finalize(self) -> bool

class RelayPhotonProcessor:
    def __init__(self, *, on_event, on_diagnostic=None, strict_transport=False,
                 extractor=None, event_source="vps_relay",
                 publish_bridge_diagnostics=True)
    @property
    def transport_was_rewritten(self) -> bool
    def process_packet(self, *, direction: str, payload: bytes) -> bytes
    def process_packets(self, *, direction: str, payload: bytes) -> list[bytes]
    def observe_packet(self, *, direction: str, payload: bytes) -> None
    def handle_decrypted_payload_for_test(self, payload, *,
        outer_message_type: int, direction: str) -> None
    def finalize(self) -> bool

def normalize_relay_radar_event(event: dict[str, Any], *, event_source="vps_relay") -> dict[str, Any]
```

## `ass_radar.relay.event_bridge`

```python
XOR_POSITION_LENGTH = 8
MOVE_POSITION_OFFSET = 9
NEW_CHARACTER_POSITION_PARAMETER = 16

class DecryptedRadarEventBridge:
    def handle_decrypted_payload(self, payload, *, outer_message_type: int,
        direction: str) -> list[dict[str, Any]]
    def handle_plain_event(self, event, *, outer_message_type: int,
        direction: str, resolution=None) -> list[dict[str, Any]]
    def drain_diagnostics(self) -> list[dict[str, Any]]

def build_radar_event_export_payload(event: dict[str, Any]) -> bytes
```

## `ass_radar.mobile_core`

```python
@dataclass(frozen=True, slots=True)
class MobileCatalog:
    maps: dict[str, dict[str, Any]]
    resource_types: tuple[tuple[int, int, str], ...]
    mob_avatars: tuple[str | None, ...]
    item_icons: tuple[str | None, ...]

@dataclass(slots=True)
class MobileRadarState:
    clock_ms: Callable[[], int]
    revision: int
    zone_session_id: int
    map_id: str | None
    zone_name: str
    map_asset: str | None
    bounds: dict[str, float]
    local_player_id: int | None
    local_player: dict[str, Any]
    players: dict[int, dict[str, Any]]
    resources: dict[int, dict[str, Any]]
    mobs: dict[int, dict[str, Any]]
    chests: dict[int, dict[str, Any]]
    objects: dict[int, dict[str, Any]]
    inventory: dict[int, dict[str, Any]]
    def snapshot(self) -> dict[str, Any]

class MobileDomainRouter:
    def __init__(self, state: MobileRadarState | None = None, *,
                 clock_ms=None, catalog_json: str | None = None)
    def dispatch(self, event: RadarEvent) -> bool
    def cleanup(self, *, now_ms: int | None = None) -> bool

class AndroidPhotonAdapter:
    def __init__(self, processor_factory=RelayPhotonProcessor, *,
                 clock_ms=None, catalog_json=None, cleanup_interval_ms=1000,
                 event_hook=None)
    def open_flow(self, flow_id: str) -> None
    def process(self, flow_id: str, direction: str,
                payload: bytes | bytearray) -> dict[str, list[bytes] | str | None]
    def close_flow(self, flow_id: str) -> bool
```

## `ass_radar.relay.gui`

```python
class RadarGui:
    def __init__(self, *, title="ass_radar", initial_zoom=1.0,
                 show_map_background=True, show_height_mask=True,
                 root_dir: Path | None = None, mask_path: Path | None = None,
                 game_path: Path | None = None, mask_padding=1,
                 on_movement_step=None)
    def start_game(self) -> None
    def toggle_auto_move(self) -> None
    def recompute_path(self) -> None
    def fit_to_screen(self) -> None
    def reset_view(self) -> None
    def world_to_screen(self, x: float, y: float) -> tuple[float, float]
    def screen_to_world(self, x: float, y: float) -> tuple[float, float]
    def current_movement_state(self) -> tuple[list[str], dict | None, bool, list]
    def update_snapshot(self, snapshot: dict[str, Any]) -> None
    def set_status(self, message: str) -> None
    def close(self) -> None
    def run(self, *, on_close=None) -> None
```

Constants are listed in [gui.md](gui.md).

## `ass_radar.relay.pathfinding`

```python
Grid = list[list[bool]]
GridPoint = tuple[int, int]
WorldPoint = tuple[float, float]

@dataclass(frozen=True)
class MovementStep:
    directions: tuple[str, ...]
    dx: float
    dy: float
    distance: float
    arrived: bool
    speed: float = 1.0

def load_walkable_grid(image_path=None, image=None, *, padding=1,
    threshold=128, max_size=None) -> Grid
def world_to_grid(wx, wy, *, center_x, center_y, extent,
    grid_width, grid_height) -> WorldPoint
def grid_to_world(gx, gy, *, center_x, center_y, extent,
    grid_width, grid_height) -> WorldPoint
def astar_path(grid, start, goal, *, heuristic="octile",
    nearest_radius=15, goal_snap_radius=40) -> list[GridPoint]
def step_toward_waypoint(current_x, current_y, waypoint, *, stop_radius=2.0,
    deadzone=0.5, slow_radius=0.0, min_speed=0.25) -> MovementStep
def compute_movement_step(player_pos, waypoints, *, waypoint_radius=4.0,
    final_radius=2.0, deadzone=0.5, final_slow_radius=0.0,
    min_speed=0.25) -> tuple[list[str], list[WorldPoint], bool, float]
```

## `ass_radar.relay.map_alignment`

```python
IMAGE_EXTENSIONS = (".webp", ".png", ".jpg", ".jpeg", ".bmp")
MAP_BG_HEX = "#141216"
MAP_BG_RGB = (20, 18, 22)
MASK_OVERLAY_RGB = (217, 70, 239)
MASK_OVERLAY_ALPHA = 105
DRAW_IMAGE_MAP_ROTATION_RAD = -0.785398
BASE_SCALE_PER_ZOOM = 4.0
DEFAULT_ZONE_BOUNDS = ZoneBounds(-412.5, -412.5, 412.5, 412.5)

@dataclass(frozen=True)
class ZoneBounds:
    min_x: float
    min_y: float
    max_x: float
    max_y: float
    extent_override: float | None = None
    center_x_override: float | None = None
    center_y_override: float | None = None
    # properties: center_x, center_y, mid_x, mid_y, width, height, extent

@dataclass(frozen=True)
class ZoneMetadata:
    zone_id: str
    name: str
    zone_type: str = ""
    pvp_type: str = ""
    tier: int | None = None
    file: str = ""
    image_name: str = ""
    bounds: ZoneBounds = DEFAULT_ZONE_BOUNDS
    # properties: extent, center_x, center_y

class DrawImageMapTransform:
    def __init__(self, *, bounds=DEFAULT_ZONE_BOUNDS, viewport_width=800,
        viewport_height=800, zoom=1.0, hx=0.0, hy=0.0,
        rotation_rad=DRAW_IMAGE_MAP_ROTATION_RAD)
    # properties: scale_factor, size, adj_x, adj_y, radar_center
    def world_to_screen(self, wx, wy) -> tuple[float, float]
    def screen_to_world(self, sx, sy) -> tuple[float, float]
    def pillow_affine_coefficients(self, image_width, image_height)
    def render_map_image(self, image: Image.Image) -> Image.Image
    def render_map_with_overlay(self, image, overlay, *,
        show_map=True, show_overlay=True) -> Image.Image | None

def build_height_mask_overlay(mask_image, *, color=MASK_OVERLAY_RGB,
    alpha=MASK_OVERLAY_ALPHA, threshold=128) -> Image.Image
def find_project_root(start_dir=None) -> Path
def find_zones_file(root=None) -> Path | None
def find_maps_dir(root=None) -> Path | None
def find_masks_dir(root=None) -> Path | None
def parse_zones_file(path=None) -> dict[str, ZoneMetadata]

class MapAssetCache:
    def __init__(self, maps_dir: Path | None = None)
    def resolve_path(self, image_key: str) -> Path | None
    def get_image(self, image_key: str) -> Image.Image | None
    def get_exact_image(self, stem: str) -> Image.Image | None
    def clear(self) -> None

class MapAlignmentManager:
    def __init__(self, *, root_dir=None, zones_path=None, maps_dir=None,
                 masks_dir=None)
    def resolve_zone(self, zone_id: str | None) -> ZoneMetadata | None
    def on_zone_change(self, zone_id, session_id=None, *,
        mask_override=None) -> bool
    @property
    def active_bounds(self) -> ZoneBounds
```

## `ass_radar.relay.gamepad`

```python
STICK_MAX = 32767

def directions_to_stick(directions: Iterable[str], speed: float = 1.0) -> tuple[int, int]

class VirtualXboxGamepad:
    def __init__(self)
    def wake(self) -> None
    def set_directions(self, directions: Iterable[str], *, speed: float = 1.0) -> None
    def release(self) -> None
    def press_button(self, name: str) -> None
    def release_button(self, name: str) -> None
    def tap_button(self, name: str) -> None
    def set_left_trigger(self, value: int) -> None
    def press_right_bumper(self) -> None
    def tap_left_thumb(self) -> None
    def close(self) -> None
```

## `ass_radar.relay.casting`

```python
@dataclass(frozen=True, slots=True)
class CastSpec:
    name: str
    button: str
    cooldown: float
    cast_time: float = 0.0
    enabled: bool = True
    modifier: str | None = None
    confirm: bool = False

DEFAULT_ROTATION = (
    CastSpec("spell_1", "x", cooldown=8.0, cast_time=0.0),
    CastSpec("spell_2", "y", cooldown=12.0, cast_time=0.0),
    CastSpec("spell_3", "b", cooldown=15.0, cast_time=0.0),
)

class CooldownTracker:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic)
    def is_ready(self, name: str, now: float | None = None) -> bool
    def remaining(self, name: str, now: float | None = None) -> float
    def mark_cast(self, spec: CastSpec, now: float | None = None, *, hold: float = 0.0) -> None
    def penalize(self, name: str, seconds: float, now: float | None = None) -> None
    def reset(self) -> None
```

## `ass_radar.relay.game_launcher`

```python
GAME_EXE_NAME = "Albion-Online_BE.exe"
INSTALL_FOLDER_NAMES = ("AlbionOnline", "Albion Online")

def find_game_executable(explicit_path: Path | None = None) -> Path | None
def launch_game(explicit_path: Path | None = None) -> tuple[Path, subprocess.Popen[bytes]]
```

## `ass_radar.relay.settings`

```python
SETTINGS_DIR = Path.home() / ".ass_radar"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"

def settings_path() -> Path
def load_settings(path: Path | None = None) -> dict[str, Any]
def save_settings(values: dict[str, Any], path: Path | None = None) -> bool
```

## `ass_radar.relay.second_desktop`

```python
@dataclass(frozen=True)
class SecondDesktopReport:
    ready: bool
    problems: tuple[str, ...]
    # plus the read values: service states, build, ini entry, sessions,
    # remote flag, screen size

CommandRunner = Callable[[Sequence[str]], str]

def run_command(command: Sequence[str]) -> str
def detect_remote_session() -> bool | None
def detect_screen_size() -> tuple[int, int] | None
def detect_active_sessions() -> int | None
def detect_termsrv_version(runner: CommandRunner) -> str | None
def version_key(termsrv_version: str | None, os_build: str | None) -> str | None
def ini_supports_version(ini_text: str, version: str) -> bool
def check_second_desktop(*, runner: CommandRunner | None = None) -> SecondDesktopReport
def format_report(report: SecondDesktopReport) -> list[str]
def main(argv: Sequence[str] | None = None) -> int
```

## `ass_radar.relay.windows_redirect`

```python
PacketAction = Literal["client_redirected", "reply_rewritten",
                       "upstream_passthrough", "unchanged"]

def rewrite_local_udp_packet(packet, *, upstream_address, upstream_port,
    listen_port, upstream_source_ports, flow_targets=None) -> PacketAction

class WindowsUdpRedirector:
    def __init__(self, upstream_host, upstream_port, listen_port, relay, *,
                 verbose=False)
    @property
    def filter(self) -> str
    def lookup_upstream(self, client_address) -> tuple[str, int] | None
    def forget_client(self, client_address) -> None
    async def start(self) -> asyncio.Task[None]
```

## `ass_radar.relay.ui_theme`

A Tk theme: colour constants (`BG = "#08070A"`, `HEADER_BG`, `RAIL_BG`,
`PANEL_BG`, `FIELD_BG`, `CHIP_BG`, `BORDER`, `TEXT`, `TEXT_DIM`, `TEXT_FAINT`,
`ACCENT = "#D946EF"`, `ACCENT_BRIGHT`), fonts, and the widgets `RoundedTabs`,
`RoundedFrame`, `RoundedField`, `HoverButton`, `ChipButton`, `AutoMoveButton`,
`ValueSlider`. Helpers: `apply_theme`, `blend_hex`, `brand_font`,
`checkbox_icons`.

## Related reading

- [events.md](events.md), [photon.md](photon.md), [relay.md](relay.md),
  [mobile-core.md](mobile-core.md), [gui.md](gui.md),
  [maps-and-pathfinding.md](maps-and-pathfinding.md): behaviour and contracts.

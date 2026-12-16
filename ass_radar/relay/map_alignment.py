"""Zone metadata loading, map image caching, and DrawImageMap coordinate alignment."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

IMAGE_EXTENSIONS = (".webp", ".png", ".jpg", ".jpeg", ".bmp")
MAP_BG_HEX = "#141216"
MAP_BG_RGB = (20, 18, 22)
# Same pink-purple as the GUI accent (``#D946EF``), so the height mask matches the theme.
MASK_OVERLAY_RGB = (217, 70, 239)
MASK_OVERLAY_ALPHA = 105
DRAW_IMAGE_MAP_ROTATION_RAD = -0.785398  # -45 degrees
BASE_SCALE_PER_ZOOM = 4.0


@dataclass(frozen=True)
class ZoneBounds:
    """World-space bounding box, center, and extent for one zone or sub-zone."""

    min_x: float
    min_y: float
    max_x: float
    max_y: float
    extent_override: float | None = None
    center_x_override: float | None = None
    center_y_override: float | None = None

    @property
    def center_x(self) -> float:
        if self.center_x_override is not None:
            return self.center_x_override
        return (self.min_x + self.max_x) / 2.0

    @property
    def center_y(self) -> float:
        if self.center_y_override is not None:
            return self.center_y_override
        return (self.min_y + self.max_y) / 2.0

    @property
    def mid_x(self) -> float:
        return self.center_x

    @property
    def mid_y(self) -> float:
        return self.center_y

    @property
    def width(self) -> float:
        return max(self.max_x - self.min_x, 1e-6)

    @property
    def height(self) -> float:
        return max(self.max_y - self.min_y, 1e-6)

    @property
    def extent(self) -> float:
        if self.extent_override is not None and self.extent_override > 0:
            return self.extent_override
        return max(self.width, self.height)


DEFAULT_ZONE_BOUNDS = ZoneBounds(min_x=-412.5, min_y=-412.5, max_x=412.5, max_y=412.5)


@dataclass(frozen=True)
class ZoneMetadata:
    """Parsed metadata entry for one zone or sub-zone."""

    zone_id: str
    name: str
    zone_type: str = ""
    pvp_type: str = ""
    tier: int | None = None
    file: str = ""
    image_name: str = ""
    bounds: ZoneBounds = DEFAULT_ZONE_BOUNDS

    @property
    def extent(self) -> float:
        return self.bounds.extent

    @property
    def center_x(self) -> float:
        return self.bounds.center_x

    @property
    def center_y(self) -> float:
        return self.bounds.center_y


class DrawImageMapTransform:
    """Exact ``DrawImageMap`` transform: offset ``(-adj_x, +adj_y)``, rotate ``-45°``, ``scale_y = -1``."""

    def __init__(
        self,
        *,
        bounds: ZoneBounds = DEFAULT_ZONE_BOUNDS,
        viewport_width: int = 800,
        viewport_height: int = 800,
        zoom: float = 1.0,
        hx: float = 0.0,
        hy: float = 0.0,
        rotation_rad: float = DRAW_IMAGE_MAP_ROTATION_RAD,
    ) -> None:
        self.bounds = bounds
        self.viewport_width = max(int(viewport_width), 1)
        self.viewport_height = max(int(viewport_height), 1)
        self.zoom = max(float(zoom), 0.05)
        self.hx = float(hx)
        self.hy = float(hy)
        self.rotation_rad = float(rotation_rad)
        self._cos = math.cos(self.rotation_rad)
        self._sin = math.sin(self.rotation_rad)

    @property
    def scale_factor(self) -> float:
        return BASE_SCALE_PER_ZOOM * self.zoom

    @property
    def size(self) -> float:
        return self.bounds.extent * self.scale_factor

    @property
    def adj_x(self) -> float:
        return (self.hx - self.bounds.center_x) * self.scale_factor

    @property
    def adj_y(self) -> float:
        return (self.hy + self.bounds.center_y) * self.scale_factor

    @property
    def radar_center(self) -> tuple[float, float]:
        return (self.viewport_width / 2.0, self.viewport_height / 2.0)

    def world_to_screen(self, wx: float, wy: float) -> tuple[float, float]:
        """Map world coordinates ``(wx, wy)`` to radar screen coordinates ``(sx, sy)``."""
        sf = self.scale_factor
        u1 = (wx - self.hx) * sf
        v1 = (wy + self.hy) * sf
        u2 = u1 * self._cos - v1 * self._sin
        v2 = u1 * self._sin + v1 * self._cos
        cx, cy = self.radar_center
        return (cx + u2, cy - v2)

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """Map radar screen coordinates ``(sx, sy)`` back to world coordinates ``(wx, wy)``."""
        cx, cy = self.radar_center
        u2 = sx - cx
        v2 = cy - sy
        u1 = u2 * self._cos + v2 * self._sin
        v1 = -u2 * self._sin + v2 * self._cos
        sf = self.scale_factor
        return (self.hx + u1 / sf, -self.hy + v1 / sf)

    def pillow_affine_coefficients(
        self, image_width: int, image_height: int
    ) -> tuple[float, float, float, float, float, float]:
        """Return Pillow ``AFFINE`` matrix mapping output ``(sx, sy)`` -> source ``(px, py)``."""
        size = max(self.size, 1e-6)
        kx = image_width / size
        ky = image_height / size
        cx, cy = self.radar_center
        c = self._cos
        s = self._sin
        a = kx * c
        b = -kx * s
        c_off = kx * (-cx * c + cy * s + self.adj_x + size / 2.0)
        d = -ky * s
        e = -ky * c
        f = ky * (cx * s + cy * c - self.adj_y + size / 2.0)
        return (a, b, c_off, d, e, f)

    def render_map_image(self, image: Image.Image) -> Image.Image:
        """Render ``image`` onto a ``viewport_width x viewport_height`` ``MAP_BG_HEX`` canvas."""
        coeffs = self.pillow_affine_coefficients(image.width, image.height)
        return image.transform(
            (self.viewport_width, self.viewport_height),
            Image.Transform.AFFINE,
            coeffs,
            resample=Image.Resampling.BILINEAR,
            fillcolor=MAP_BG_RGB,
        )

    def render_map_with_overlay(
        self,
        image: Image.Image | None,
        overlay: Image.Image | None,
        *,
        show_map: bool = True,
        show_overlay: bool = True,
    ) -> Image.Image | None:
        """Render map background and/or transparent height-mask overlay onto ``MAP_BG_HEX``."""
        has_map = show_map and image is not None
        has_overlay = show_overlay and overlay is not None
        if not has_map and not has_overlay:
            return None

        if has_map:
            assert image is not None
            base_rgba = image if image.mode == "RGBA" else image.convert("RGBA")
            coeffs = self.pillow_affine_coefficients(base_rgba.width, base_rgba.height)
            canvas_rgba = base_rgba.transform(
                (self.viewport_width, self.viewport_height),
                Image.Transform.AFFINE,
                coeffs,
                resample=Image.Resampling.BILINEAR,
                fillcolor=(*MAP_BG_RGB, 255),
            )
        else:
            canvas_rgba = Image.new("RGBA", (self.viewport_width, self.viewport_height), (*MAP_BG_RGB, 255))

        if has_overlay:
            assert overlay is not None
            ov_rgba = overlay if overlay.mode == "RGBA" else overlay.convert("RGBA")
            ov_coeffs = self.pillow_affine_coefficients(ov_rgba.width, ov_rgba.height)
            warped_ov = ov_rgba.transform(
                (self.viewport_width, self.viewport_height),
                Image.Transform.AFFINE,
                ov_coeffs,
                resample=Image.Resampling.NEAREST,
                fillcolor=(0, 0, 0, 0),
            )
            canvas_rgba = Image.alpha_composite(canvas_rgba, warped_ov)

        return canvas_rgba.convert("RGB")


def build_height_mask_overlay(
    mask_image: Image.Image,
    *,
    color: tuple[int, int, int] = MASK_OVERLAY_RGB,
    alpha: int = MASK_OVERLAY_ALPHA,
    threshold: int = 128,
) -> Image.Image:
    """Create an RGBA overlay where black blocked pixels become transparent magenta/purple."""
    gray = mask_image.convert("L")
    alpha_lut = [alpha if v < threshold else 0 for v in range(256)]
    alpha_band = gray.point(alpha_lut)
    overlay = Image.new("RGBA", gray.size, (*color, 0))
    overlay.putalpha(alpha_band)
    return overlay


def find_project_root(start_dir: Path | None = None) -> Path:
    """Locate the directory containing ``zones.json``/``zones.js`` or ``Maps``/``maps``."""
    candidates: list[Path] = []
    if start_dir is not None:
        candidates.append(start_dir)
    candidates.append(Path.cwd())
    candidates.append(Path(__file__).resolve().parents[2])
    for candidate in candidates:
        for filename in ("zones.json", "zones.js"):
            if (candidate / filename).is_file():
                return candidate
        for dirname in ("Maps", "maps"):
            if (candidate / dirname).is_dir():
                return candidate
    return Path(__file__).resolve().parents[2]


def find_zones_file(root: Path | None = None) -> Path | None:
    base = find_project_root(root)
    for filename in ("zones.json", "zones.js"):
        candidate = base / filename
        if candidate.is_file():
            return candidate
    return None


def find_maps_dir(root: Path | None = None) -> Path | None:
    base = find_project_root(root)
    for dirname in ("Maps", "maps"):
        candidate = base / dirname
        if candidate.is_dir():
            return candidate
    return None


def find_masks_dir(root: Path | None = None) -> Path | None:
    base = find_project_root(root)
    for dirname in ("Masks", "masks"):
        candidate = base / dirname
        if candidate.is_dir():
            return candidate
    return None


def parse_zones_file(path: Path | None = None) -> dict[str, ZoneMetadata]:
    """Load and parse ``zones.json`` or ``zones.js`` in pure Python without Node.js."""
    target = path if path is not None else find_zones_file()
    if target is None or not target.is_file():
        return {}
    raw_text = target.read_text(encoding="utf-8")
    data = _parse_zones_payload(raw_text)
    if not isinstance(data, dict):
        return {}
    result: dict[str, ZoneMetadata] = {}
    for raw_id, entry in data.items():
        if not isinstance(raw_id, str) or not isinstance(entry, dict):
            continue
        bounds = _parse_zone_bounds(entry)
        tier_raw = entry.get("tier")
        tier = int(tier_raw) if isinstance(tier_raw, int) and not isinstance(tier_raw, bool) else None
        image_name = str(entry.get("image") or entry.get("map") or entry.get("mapImage") or raw_id)
        result[raw_id] = ZoneMetadata(
            zone_id=raw_id,
            name=str(entry.get("name") or raw_id),
            zone_type=str(entry.get("type") or ""),
            pvp_type=str(entry.get("pvpType") or ""),
            tier=tier,
            file=str(entry.get("file") or ""),
            image_name=image_name,
            bounds=bounds,
        )
    return result


def _parse_zones_payload(text: str) -> Any:
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    cleaned = _strip_js_comments(stripped)
    cleaned = re.sub(
        r"^(?:export\s+default|module\.exports\s*=|exports\.[A-Za-z_$][\w$]*\s*=|(?:const|let|var)\s+[A-Za-z_$][\w$]*\s*=)\s*",
        "",
        cleaned,
    ).strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    cleaned = _quote_unquoted_js_keys(cleaned)
    cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
    return json.loads(cleaned)


def _strip_js_comments(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_string: str | None = None
    escaped = False
    while i < n:
        ch = text[i]
        if in_string is not None:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_string:
                in_string = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_string = ch
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2)
            i = n if nl == -1 else nl
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _quote_unquoted_js_keys(text: str) -> str:
    pattern = re.compile(r'([{,]\s*)([A-Za-z_$][\w$]*)(\s*:)')
    out: list[str] = []
    i = 0
    n = len(text)
    in_string: str | None = None
    escaped = False
    segment_start = 0
    while i < n:
        ch = text[i]
        if in_string is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_string:
                in_string = None
            i += 1
            continue
        if ch in ('"', "'"):
            out.append(pattern.sub(r'\1"\2"\3', text[segment_start:i]))
            in_string = ch
            str_start = i
            i += 1
            while i < n:
                c2 = text[i]
                if escaped:
                    escaped = False
                elif c2 == "\\":
                    escaped = True
                elif c2 == in_string:
                    i += 1
                    break
                i += 1
            raw_str = text[str_start:i]
            if raw_str.startswith("'"):
                raw_str = json.dumps(raw_str[1:-1])
            out.append(raw_str)
            in_string = None
            segment_start = i
            continue
        i += 1
    out.append(pattern.sub(r'\1"\2"\3', text[segment_start:]))
    return "".join(out)


def _parse_zone_bounds(entry: dict[str, Any]) -> ZoneBounds:
    raw_bounds = entry.get("bounds")
    min_x, min_y, max_x, max_y = (
        DEFAULT_ZONE_BOUNDS.min_x,
        DEFAULT_ZONE_BOUNDS.min_y,
        DEFAULT_ZONE_BOUNDS.max_x,
        DEFAULT_ZONE_BOUNDS.max_y,
    )
    if isinstance(raw_bounds, dict):
        min_pt = raw_bounds.get("min")
        max_pt = raw_bounds.get("max")
        if (
            isinstance(min_pt, list)
            and isinstance(max_pt, list)
            and len(min_pt) == 2
            and len(max_pt) == 2
        ):
            try:
                bx0, by0, bx1, by1 = float(min_pt[0]), float(min_pt[1]), float(max_pt[0]), float(max_pt[1])
                if all(math.isfinite(v) for v in (bx0, by0, bx1, by1)) and bx1 > bx0 and by1 > by0:
                    min_x, min_y, max_x, max_y = bx0, by0, bx1, by1
            except (TypeError, ValueError):
                pass

    extent_override = _finite_positive(entry.get("extent"))
    center_x_override: float | None = None
    center_y_override: float | None = None
    raw_center = entry.get("center")
    if isinstance(raw_center, dict):
        center_x_override = _finite_float(raw_center.get("x"))
        center_y_override = _finite_float(raw_center.get("y"))
    elif isinstance(raw_center, list) and len(raw_center) == 2:
        center_x_override = _finite_float(raw_center[0])
        center_y_override = _finite_float(raw_center[1])

    if (
        raw_bounds is None
        and extent_override is not None
        and center_x_override is not None
        and center_y_override is not None
    ):
        half = extent_override / 2.0
        min_x, max_x = center_x_override - half, center_x_override + half
        min_y, max_y = center_y_override - half, center_y_override + half

    return ZoneBounds(
        min_x=min_x,
        min_y=min_y,
        max_x=max_x,
        max_y=max_y,
        extent_override=extent_override,
        center_x_override=center_x_override,
        center_y_override=center_y_override,
    )


def _finite_float(value: Any) -> float | None:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _finite_positive(value: Any) -> float | None:
    num = _finite_float(value)
    return num if num is not None and num > 0.0 else None


class MapAssetCache:
    """In-memory cache for map background images resolved from ``./Maps`` / ``./maps``."""

    def __init__(self, maps_dir: Path | None = None) -> None:
        self.maps_dir = maps_dir if maps_dir is not None else find_maps_dir()
        self._paths_by_stem: dict[str, Path] = {}
        self._images: dict[str, Image.Image | None] = {}
        self._index_directory()

    def _index_directory(self) -> None:
        if self.maps_dir is None or not self.maps_dir.is_dir():
            return
        for entry in self.maps_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() in IMAGE_EXTENSIONS:
                self._paths_by_stem.setdefault(entry.stem, entry)

    def resolve_path(self, image_key: str) -> Path | None:
        if not image_key:
            return None
        stem = Path(image_key).stem if "." in image_key else image_key
        for candidate in _zone_id_candidates(stem):
            path = self._paths_by_stem.get(candidate)
            if path is not None:
                return path
        return None

    def get_image(self, image_key: str) -> Image.Image | None:
        """Load and cache the PIL image for ``image_key``, or ``None`` if unavailable."""
        if not image_key:
            return None
        if image_key in self._images:
            return self._images[image_key]
        path = self.resolve_path(image_key)
        return self._load_and_cache(image_key, path)

    def get_exact_image(self, stem: str) -> Image.Image | None:
        """Load and cache an image matching ``stem`` exactly (no prefix stripping)."""
        if not stem:
            return None
        if stem in self._images:
            return self._images[stem]
        path = self._paths_by_stem.get(stem)
        return self._load_and_cache(stem, path)

    def _load_and_cache(self, cache_key: str, path: Path | None) -> Image.Image | None:
        if path is None:
            self._images[cache_key] = None
            return None
        try:
            with Image.open(path) as img:
                loaded = img.convert("RGB")
                loaded.load()
        except Exception:
            self._images[cache_key] = None
            return None
        self._images[cache_key] = loaded
        return loaded

    def clear(self) -> None:
        self._images.clear()


class MapAlignmentManager:
    """Coordinates zone metadata lookup, map image caching, and active zone resolution."""

    def __init__(
        self,
        *,
        root_dir: Path | None = None,
        zones_path: Path | None = None,
        maps_dir: Path | None = None,
        masks_dir: Path | None = None,
    ) -> None:
        resolved_root = find_project_root(root_dir)
        self.root_dir = resolved_root
        self.zones = parse_zones_file(zones_path if zones_path is not None else find_zones_file(resolved_root))
        self.zones_by_file = {z.file: z for z in self.zones.values() if z.file}
        self.assets = MapAssetCache(maps_dir if maps_dir is not None else find_maps_dir(resolved_root))
        resolved_masks_dir = masks_dir if masks_dir is not None else find_masks_dir(resolved_root)
        self.mask_assets = MapAssetCache(resolved_masks_dir) if resolved_masks_dir is not None else None
        self.active_zone_id: str | None = None
        self.active_session_id: int | None = None
        self.active_metadata: ZoneMetadata | None = None
        self.active_image: Image.Image | None = None
        self.active_mask_image: Image.Image | None = None
        self.active_mask_overlay: Image.Image | None = None
        self.active_mask_is_explicit: bool = False
        self._overlay_cache: dict[int, Image.Image] = {}

    def resolve_zone(self, zone_id: str | None) -> ZoneMetadata | None:
        if not zone_id:
            return None
        for candidate in _zone_id_candidates(zone_id):
            entry = self.zones.get(candidate)
            if entry is not None:
                return entry
            by_file = self.zones_by_file.get(candidate)
            if by_file is not None:
                return by_file
        return None

    def on_zone_change(
        self,
        zone_id: str | None,
        session_id: int | None = None,
        *,
        mask_override: Path | None = None,
    ) -> bool:
        """Update active zone metadata and cached background/mask images when zone or session changes."""
        normalized_id = str(zone_id) if zone_id else None
        if normalized_id == self.active_zone_id and session_id == self.active_session_id:
            return False
        self.active_zone_id = normalized_id
        self.active_session_id = session_id
        self.active_metadata = self.resolve_zone(normalized_id)
        asset_key = (
            self.active_metadata.image_name or self.active_metadata.zone_id
            if self.active_metadata is not None
            else normalized_id
        )
        self.active_image = self.assets.get_image(asset_key) if asset_key else None
        self.active_mask_image, self.active_mask_is_explicit = self._resolve_mask(asset_key, mask_override)
        if self.active_mask_is_explicit and self.active_mask_image is not None:
            cache_key = id(self.active_mask_image)
            overlay = self._overlay_cache.get(cache_key)
            if overlay is None:
                overlay = build_height_mask_overlay(self.active_mask_image)
                self._overlay_cache[cache_key] = overlay
            self.active_mask_overlay = overlay
        else:
            self.active_mask_overlay = None
        return True

    def _resolve_mask(self, asset_key: str | None, mask_override: Path | None) -> tuple[Image.Image | None, bool]:
        if mask_override is not None:
            if mask_override.is_file():
                try:
                    with Image.open(mask_override) as opened:
                        loaded = opened.convert("L")
                        loaded.load()
                    return loaded, True
                except Exception:
                    return None, False
            if mask_override.is_dir() and asset_key:
                override_cache = MapAssetCache(mask_override)
                img = override_cache.get_image(asset_key)
                if img is not None:
                    return img, True
        if asset_key:
            for candidate in _zone_id_candidates(asset_key):
                height_img = self.assets.get_exact_image(f"{candidate}_height")
                if height_img is not None:
                    return height_img, True
        if self.mask_assets is not None and asset_key:
            img = self.mask_assets.get_image(asset_key)
            if img is not None:
                return img, True
        default_mask = self.root_dir / "mask.png"
        if default_mask.is_file():
            try:
                with Image.open(default_mask) as opened:
                    loaded = opened.convert("L")
                    loaded.load()
                return loaded, True
            except Exception:
                pass
        return self.active_image, False

    @property
    def active_bounds(self) -> ZoneBounds:
        return self.active_metadata.bounds if self.active_metadata is not None else DEFAULT_ZONE_BOUNDS


def _zone_id_candidates(zone_id: str) -> tuple[str, ...]:
    candidates = [zone_id]
    if "@" in zone_id:
        base = zone_id.split("@", 1)[0]
        if base:
            candidates.append(base)
    if "_" in zone_id:
        prefix = zone_id.split("_", 1)[0]
        if prefix:
            candidates.append(prefix)
    return tuple(dict.fromkeys(candidates))

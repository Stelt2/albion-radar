"""Item id to display name table, taken from the AlbionFlipper item list.

The list ships inside the package as ``data/items.txt``. It is read once, on the
first lookup, and kept in memory. A missing or bad file never stops the app: the
readable form of the id is used instead.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path

ITEM_NAMES_PATH = Path(__file__).with_name("data") / "items.txt"

_ENCHANT_SUFFIX = re.compile(r"@\d+$")
_TIER_PREFIX = re.compile(r"^T\d+_")
_LINE = re.compile(r"^\s*(?:\d+\s*:\s*)?([^:\s]+)\s*:\s*(.+?)\s*$")
_CACHE: dict[Path, dict[str, str]] = {}
_LOCK = threading.RLock()

QUALITY_WORDS = {
    1: "Normal",
    2: "Good",
    3: "Outstanding",
    4: "Excellent",
    5: "Masterpiece",
}
QUALITY_LETTERS = {1: "N", 2: "G", 3: "O", 4: "E", 5: "M"}


def load_item_names(path: str | Path | None = None) -> dict[str, str]:
    """Return the id to name table, reading the file only once."""
    target = Path(path) if path is not None else ITEM_NAMES_PATH
    with _LOCK:
        cached = _CACHE.get(target)
        if cached is not None:
            return cached
        names = _read_names(target)
        _CACHE[target] = names
        return names


def item_name(
    item_group_type_id: object = None,
    item_type_id: object = None,
    *,
    path: str | Path | None = None,
) -> str:
    """Return the display name for one item id, or a readable fallback."""
    names = load_item_names(path)
    group = item_group_type_id if isinstance(item_group_type_id, str) else None
    item = item_type_id if isinstance(item_type_id, str) else None
    group = _ENCHANT_SUFFIX.sub("", group.strip()) if group else None
    item = _ENCHANT_SUFFIX.sub("", item.strip()) if item else None
    for candidate in (group, item):
        if candidate:
            name = names.get(candidate)
            if name:
                return name
    return readable_item_id(group or item or "")


def readable_item_id(value: object) -> str:
    """Return an upper case id with the tier removed and spaces for underscores."""
    if not isinstance(value, str) or not value:
        return "-"
    text = _ENCHANT_SUFFIX.sub("", value.strip())
    text = _TIER_PREFIX.sub("", text)
    text = text.replace("_", " ").strip()
    return text.upper() or "-"


def quality_label(value: object) -> str:
    """Return the quality as a word and a number, for example ``Excellent 4``."""
    if not isinstance(value, int) or isinstance(value, bool):
        return "-"
    word = QUALITY_WORDS.get(value)
    return f"{word} {value}" if word else str(value)


def quality_short(value: object) -> str:
    """Return the short quality, for example ``E4``."""
    if not isinstance(value, int) or isinstance(value, bool):
        return "-"
    letter = QUALITY_LETTERS.get(value)
    return f"{letter}{value}" if letter else str(value)


def clear_item_names_cache() -> None:
    """Drop the parsed tables. Tests use this; the app does not need it."""
    with _LOCK:
        _CACHE.clear()


def _read_names(path: Path) -> dict[str, str]:
    names: dict[str, str] = {}
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                match = _LINE.match(line)
                if match is None:
                    continue
                key = _ENCHANT_SUFFIX.sub("", match.group(1).strip())
                name = match.group(2).strip()
                if key and name:
                    names[key] = name
    except OSError:
        return {}
    return names

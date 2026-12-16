"""Small JSON settings store for the radar GUI.

The GUI saves its tick boxes, filter, tier choices, zoom and combat timers in
``~/.ass_radar/settings.json``. Bad or missing files load as empty settings.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SETTINGS_DIR = Path.home() / ".ass_radar"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"


def settings_path() -> Path:
    """Return the default settings file path."""
    return SETTINGS_FILE


def load_settings(path: Path | None = None) -> dict[str, Any]:
    """Return the saved settings, or an empty dict when there are none."""
    target = path or SETTINGS_FILE
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(values: dict[str, Any], path: Path | None = None) -> bool:
    """Write the settings atomically. Return ``False`` on a file error."""
    target = path or SETTINGS_FILE
    temp = target.with_name(target.name + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(
            json.dumps(values, indent=2, sort_keys=True), encoding="utf-8"
        )
        os.replace(temp, target)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        return False
    return True

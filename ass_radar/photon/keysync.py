"""Key-sync event code helpers for Photon encrypted payloads."""

from __future__ import annotations

CURRENT_KEY_SYNC_EVENT_CODE = 602
KEY_SYNC_EVENT_CODES = frozenset({600, CURRENT_KEY_SYNC_EVENT_CODE})


def is_key_sync_event_code(value: object) -> bool:
    try:
        return int(value) in KEY_SYNC_EVENT_CODES  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False



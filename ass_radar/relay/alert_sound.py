"""Alert sounds for the radar GUI.

Every alert uses :func:`play_alert`. The choices are the window bell the app
already used and three short tones that the app makes itself. Each choice is
made into a small WAV in memory, scaled by the volume, and played with the
Windows ``winsound`` player. Where that player is not available, the window
bell is the fallback. A volume of 0 makes no sound; the GUI keeps the Mute
switch.
"""

from __future__ import annotations

import array
import io
import math
import wave
from typing import Any, Callable

SOUND_CHOICES = ("bell", "low", "mid", "high")
SOUND_LABELS = {
    "bell": "Bell",
    "low": "Low tone",
    "mid": "Mid tone",
    "high": "High tone",
}
DEFAULT_SOUND = "bell"
DEFAULT_VOLUME = 60
MIN_VOLUME = 0
MAX_VOLUME = 100
SAMPLE_RATE = 22050

# name: (frequency in Hz, length in seconds, strength of the second harmonic)
_TONES: dict[str, tuple[float, float, float]] = {
    "bell": (880.0, 0.35, 0.5),
    "low": (440.0, 0.16, 0.25),
    "mid": (660.0, 0.16, 0.25),
    "high": (990.0, 0.16, 0.25),
}


def normalize_sound(value: Any) -> str:
    """Return a known sound name, or the default for a bad value."""
    if isinstance(value, str) and value in SOUND_CHOICES:
        return value
    return DEFAULT_SOUND


def clamp_volume(value: Any) -> int:
    """Return a whole volume from 0 to 100, or the default for a bad value."""
    if isinstance(value, bool):
        return DEFAULT_VOLUME
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_VOLUME
    if not math.isfinite(number):
        return DEFAULT_VOLUME
    return max(MIN_VOLUME, min(MAX_VOLUME, int(round(number))))


def play_alert(
    sound: str,
    volume: int,
    *,
    bell: Callable[[], None] | None = None,
) -> bool:
    """Play one alert sound at the chosen volume, and say whether it played."""
    level = clamp_volume(volume)
    if level <= 0:
        return False
    data = _tone_wav(normalize_sound(sound), level)
    if data is not None:
        try:
            import winsound
        except ImportError:
            winsound = None  # type: ignore[assignment]
        if winsound is not None:
            try:
                winsound.PlaySound(
                    data,
                    winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
            except (RuntimeError, OSError):
                pass
            else:
                return True
    if bell is None:
        return False
    try:
        bell()
    except Exception:  # noqa: BLE001 - a failed sound must not stop the app
        return False
    return True


def _tone_wav(sound: str, volume: int) -> bytes | None:
    """Return a small mono WAV of the tone, or None for an unknown sound."""
    spec = _TONES.get(sound)
    if spec is None:
        return None
    frequency, seconds, harmonic = spec
    amplitude = 32767.0 * 0.45 * (clamp_volume(volume) / 100.0)
    frames = int(SAMPLE_RATE * seconds)
    samples = array.array("h")
    for index in range(frames):
        moment = index / SAMPLE_RATE
        envelope = math.exp(-4.0 * moment / seconds)
        value = math.sin(2.0 * math.pi * frequency * moment) + harmonic * math.sin(
            4.0 * math.pi * frequency * moment
        )
        samples.append(int(amplitude * envelope * value / (1.0 + harmonic)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(samples.tobytes())
    return buffer.getvalue()

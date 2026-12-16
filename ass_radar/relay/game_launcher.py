"""Start the game client from the radar GUI."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

GAME_EXE_NAME = "Albion-Online_BE.exe"
INSTALL_FOLDER_NAMES = ("AlbionOnline", "Albion Online")


def _candidate_paths() -> list[Path]:
    """Return the common Windows install locations of the game client."""
    roots: list[Path] = []
    for env_name in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        base = os.environ.get(env_name)
        if base:
            roots.append(Path(base))
    candidates: list[Path] = []
    for root in roots:
        for folder in INSTALL_FOLDER_NAMES:
            candidates.append(root / folder / "game" / GAME_EXE_NAME)
            candidates.append(root / folder / GAME_EXE_NAME)
        for folder in INSTALL_FOLDER_NAMES:
            candidates.append(
                root / "Steam" / "steamapps" / "common" / folder / "game" / GAME_EXE_NAME
            )
    return candidates


def find_game_executable(explicit_path: Path | None = None) -> Path | None:
    """Return the game executable, or ``None`` when no install is found.

    ``explicit_path`` wins when it is set: it can be the executable itself or
    the folder that holds it.
    """
    if explicit_path is not None:
        path = Path(explicit_path).expanduser()
        if path.is_dir():
            path = path / GAME_EXE_NAME
        return path if path.is_file() else None
    for candidate in _candidate_paths():
        if candidate.is_file():
            return candidate
    return None


def launch_game(explicit_path: Path | None = None) -> tuple[Path, subprocess.Popen[bytes]]:
    """Start the game client and return its path with the process handle."""
    executable = find_game_executable(explicit_path)
    if executable is None:
        raise RuntimeError(
            "game client not found. Give the full path to the game program with --game-path."
        )
    process = subprocess.Popen([str(executable)], cwd=str(executable.parent))
    return executable, process

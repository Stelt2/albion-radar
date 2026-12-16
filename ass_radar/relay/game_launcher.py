"""Start the game client from the radar GUI."""

from __future__ import annotations

import ctypes
import os
import subprocess
from pathlib import Path

GAME_EXE_NAME = "Albion-Online_BE.exe"
INSTALL_FOLDER_NAMES = ("AlbionOnline", "Albion Online")
_GW_OWNER = 4
_SW_RESTORE = 9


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


def bring_game_to_front(process: subprocess.Popen[bytes] | None = None) -> bool:
    """Restore and focus a visible game window, returning whether focus succeeded."""
    if os.name != "nt":
        return False

    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    target_pid = process.pid if process is not None else None
    process_query_limited_information = 0x1000
    image_buffer_length = 32768
    matching_windows: list[int] = []

    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    )
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.EnumWindows.argtypes = (
        ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM),
        wintypes.LPARAM,
    )
    user32.EnumWindows.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.SetForegroundWindow.restype = wintypes.BOOL

    def is_game_process(pid: int) -> bool:
        if target_pid is not None and pid == target_pid:
            return True
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return False
        try:
            image = ctypes.create_unicode_buffer(image_buffer_length)
            image_length = wintypes.DWORD(len(image))
            if not kernel32.QueryFullProcessImageNameW(
                handle, 0, image, ctypes.byref(image_length)
            ):
                return False
            return Path(image.value).name.casefold() == GAME_EXE_NAME.casefold()
        finally:
            kernel32.CloseHandle(handle)

    def find_game_window(hwnd: int, _parameter: int) -> bool:
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, _GW_OWNER):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if is_game_process(pid.value):
            matching_windows.append(hwnd)
            return False
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(
        find_game_window
    )
    user32.EnumWindows(callback, 0)
    if not matching_windows:
        return False

    window = matching_windows[0]
    user32.ShowWindow(window, _SW_RESTORE)
    return bool(user32.SetForegroundWindow(window))

"""Check the setup for a second Windows desktop.

The radar can run on a second Windows desktop of the same PC. The game and the
radar then keep running while the main desktop stays free. That needs a machine
setup that the code cannot install: a second Windows user, RDP Wrapper CnC, and
a Remote Desktop connection to 127.0.0.2.

This module reads the machine state and prints what is missing. Run it from a
terminal::

    python -m ass_radar.relay.second_desktop

The command exits with 0 when the setup is ready and 1 when something is
missing. It only reads state. It never changes the machine.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Sequence

# The RDP Wrapper CnC service and the Remote Desktop service it depends on.
RDPWRAP_SERVICE = "rdpwrap"
TERM_SERVICE = "TermService"
# The address the setup connects to, so the two sessions stay on one PC.
ENDPOINT = "127.0.0.2"
# The setup uses this screen size for the remote desktop.
EXPECTED_SCREEN_SIZE = (1920, 1080)
# RDP Wrapper keeps one .ini file with a section for each Windows build.
RDPWRAP_INI_PATHS = (
    Path("C:/Program Files/RDP Wrapper/rdpwrap.ini"),
    Path("C:/Program Files/RDP Wrapper/rdpwrap.ini.template"),
    Path("C:/Program Files (x86)/RDP Wrapper/rdpwrap.ini"),
)

CommandRunner = Callable[[list[str]], str]

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_STATE_PATTERN = re.compile(r"STATE\s*:\s*\d+\s+([A-Z_]+)")
_BUILD_PATTERN = re.compile(r"CurrentBuild\s+REG_\w+\s+(\S+)")
_VERSION_PATTERN = re.compile(r"\b\d+\.\d+\.\d+\.\d+\b")
# Window station states from the Windows Terminal Services API.
WTS_CURRENT_SERVER_HANDLE = 0
WTS_ACTIVE = 0


@dataclass
class SecondDesktopReport:
    """The state of the second-desktop setup on this machine."""

    windows: bool = True
    remote_session: bool = False
    rdp_wrapper_installed: bool = False
    rdp_wrapper_running: bool = False
    term_service_running: bool = False
    ini_path: Path | None = None
    os_build: str | None = None
    termsrv_version: str | None = None
    version_key: str | None = None
    build_supported: bool | None = None
    session_count: int = 0
    screen_size: tuple[int, int] | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Return ``True`` when the setup has no problem."""
        return not self.problems


def run_command(command: Sequence[str]) -> str:
    """Run one read-only command and return its standard output."""
    try:
        result = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout or ""


def detect_remote_session() -> bool | None:
    """Return ``True`` inside a Remote Desktop session, else ``None`` off Windows."""
    try:
        import ctypes

        return bool(ctypes.windll.user32.GetSystemMetrics(0x1000))
    except (AttributeError, OSError):
        return None


def detect_screen_size() -> tuple[int, int] | None:
    """Return the primary screen size in pixels, or ``None`` off Windows."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        return (int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1)))
    except (AttributeError, OSError):
        return None


def detect_active_sessions() -> int | None:
    """Return the number of active logon sessions, or ``None`` when unknown.

    ``qwinsta`` prints its state words in the language of Windows, so this reads
    the Terminal Services API instead. The state values are numbers there.
    """
    try:
        import ctypes

        class SessionInfo(ctypes.Structure):
            _fields_ = [
                ("SessionId", ctypes.c_uint32),
                ("WinStationName", ctypes.c_wchar_p),
                ("State", ctypes.c_uint32),
            ]

        wtsapi = ctypes.windll.wtsapi32
        count = ctypes.c_ulong(0)
        pointer = ctypes.POINTER(SessionInfo)()
        opened = wtsapi.WTSEnumerateSessionsW(
            WTS_CURRENT_SERVER_HANDLE, 0, 1, ctypes.byref(pointer), ctypes.byref(count)
        )
        if not opened:
            return None
        try:
            states = [pointer[index].State for index in range(count.value)]
        finally:
            wtsapi.WTSFreeMemory(pointer)
        return sum(1 for state in states if state == WTS_ACTIVE)
    except (AttributeError, OSError):
        return None


def _service_state(name: str, runner: CommandRunner) -> str | None:
    """Return the service state, or ``None`` when the service is not installed."""
    output = runner(["sc.exe", "query", name])
    match = _STATE_PATTERN.search(output)
    return match.group(1) if match else None


def _os_build(runner: CommandRunner) -> str | None:
    """Return the Windows build number, for example ``22631``."""
    output = runner(
        [
            "reg.exe",
            "query",
            r"HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion",
            "/v",
            "CurrentBuild",
        ]
    )
    match = _BUILD_PATTERN.search(output)
    return match.group(1) if match else None


def detect_termsrv_version(runner: CommandRunner) -> str | None:
    """Return the ``termsrv.dll`` file version, for example ``10.0.19041.7548``.

    ``rdpwrap.ini`` names its sections by this version, not by the Windows build
    number. Windows 10 22H2 reports build 19045 but ships ``10.0.19041.<n>``.
    """
    output = runner(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "(Get-Item -LiteralPath (Join-Path $env:SystemRoot "
            "'System32\\termsrv.dll')).VersionInfo.FileVersion",
        ]
    )
    match = _VERSION_PATTERN.search(output)
    return match.group(0) if match else None


def version_key(termsrv_version: str | None, os_build: str | None) -> str | None:
    """Return the version string to look for in ``rdpwrap.ini``."""
    if termsrv_version:
        return termsrv_version
    if os_build:
        return f"10.0.{os_build}"
    return None


def ini_supports_version(ini_text: str, version: str) -> bool:
    """Return ``True`` when the RDP Wrapper .ini file has a section for the version."""
    if not version:
        return False
    return re.search(rf"^\s*\[{re.escape(version)}\b", ini_text, re.MULTILINE) is not None


def _read_ini(paths: Sequence[Path]) -> tuple[Path | None, str]:
    for path in paths:
        try:
            return path, path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return None, ""


def check_second_desktop(
    runner: CommandRunner | None = None,
    *,
    platform: str | None = None,
    remote_session: bool | None = None,
    screen_size: tuple[int, int] | None = None,
    session_count: int | None = None,
    ini_paths: Sequence[Path] = RDPWRAP_INI_PATHS,
) -> SecondDesktopReport:
    """Read the machine state and return a report. This function never raises."""
    run = runner or run_command
    system = platform if platform is not None else sys.platform
    report = SecondDesktopReport(windows=system.startswith("win"))
    if not report.windows:
        report.problems.append("This check needs Windows. Run it on the PC that runs the game.")
        return report

    state = _service_state(RDPWRAP_SERVICE, run)
    report.rdp_wrapper_installed = state is not None
    report.rdp_wrapper_running = state == "RUNNING"
    report.term_service_running = _service_state(TERM_SERVICE, run) == "RUNNING"
    report.os_build = _os_build(run)
    report.termsrv_version = detect_termsrv_version(run)
    report.version_key = version_key(report.termsrv_version, report.os_build)
    report.ini_path, ini_text = _read_ini(ini_paths)
    if report.ini_path is not None and report.version_key:
        report.build_supported = ini_supports_version(ini_text, report.version_key)
    counted = detect_active_sessions() if session_count is None else session_count
    report.session_count = counted

    remote = detect_remote_session() if remote_session is None else remote_session
    report.remote_session = bool(remote)
    measured = detect_screen_size() if screen_size is None else screen_size
    report.screen_size = measured

    if not report.rdp_wrapper_installed:
        report.problems.append(
            "RDP Wrapper is not installed. Turn off antivirus, install RDP Wrapper CnC, "
            "then turn antivirus on again."
        )
    elif not report.rdp_wrapper_running:
        report.problems.append(
            "The RDP Wrapper service is not running. Start it: sc start rdpwrap"
        )
    if report.rdp_wrapper_installed and report.ini_path is None:
        report.problems.append(
            "rdpwrap.ini was not found. Install RDP Wrapper CnC again."
        )
    if report.build_supported is False and report.version_key:
        report.problems.append(
            f"rdpwrap.ini has no entry for {report.version_key}. Get the latest "
            "rdpwrap.ini from the RDP Wrapper project, or install a newer RDP Wrapper CnC."
        )
    if not report.term_service_running:
        report.problems.append(
            "The Remote Desktop service (TermService) is not running. Remote Desktop "
            "cannot work. Start it: sc start TermService"
        )
    sessions = report.session_count
    if sessions is None:
        pass
    elif sessions < 2:
        found = "No Windows session is" if sessions == 0 else f"Only {sessions} Windows session is"
        report.problems.append(
            f"{found} active. Make a second Windows user, then connect with Remote "
            f"Desktop to {ENDPOINT} as that user."
        )
    if not report.remote_session:
        report.problems.append(
            f"The radar is not in a Remote Desktop session. Connect to {ENDPOINT} with "
            "Remote Desktop, then start the radar inside that window."
        )
    if report.remote_session and report.screen_size not in (None, EXPECTED_SCREEN_SIZE):
        width, height = report.screen_size or (0, 0)
        report.problems.append(
            f"The remote screen is {width}x{height}. Set "
            f"{EXPECTED_SCREEN_SIZE[0]}x{EXPECTED_SCREEN_SIZE[1]} in the Remote Desktop "
            "window or in the display settings of the remote session."
        )
    return report


def format_report(report: SecondDesktopReport) -> list[str]:
    """Return the report as plain text lines for a terminal."""
    lines = ["Second desktop check"]
    if not report.windows:
        lines.append("System: not Windows")
    else:
        lines.append(f"Windows build: {report.os_build or 'unknown'}")
        lines.append(f"termsrv.dll version: {report.termsrv_version or 'unknown'}")
        lines.append(
            "RDP Wrapper service: "
            + ("running" if report.rdp_wrapper_running else "not running")
            if report.rdp_wrapper_installed
            else "RDP Wrapper service: not installed"
        )
        ini_label = str(report.ini_path) if report.ini_path is not None else "not found"
        lines.append(f"rdpwrap.ini: {ini_label}")
        if report.build_supported is True:
            lines.append(f"Entry for {report.version_key} in rdpwrap.ini: yes")
        elif report.build_supported is False:
            lines.append(f"Entry for {report.version_key} in rdpwrap.ini: no")
        sessions = report.session_count
        lines.append(
            "Active Windows sessions: " + ("unknown" if sessions is None else str(sessions))
        )
        lines.append(
            "This window: " + ("Remote Desktop" if report.remote_session else "local desktop")
        )
        if report.screen_size is not None:
            width, height = report.screen_size
            lines.append(f"Screen size: {width}x{height}")
    if report.problems:
        lines.append("")
        lines.append(f"Problems ({len(report.problems)}):")
        lines.extend(f"- {problem}" for problem in report.problems)
    else:
        lines.append("")
        lines.append("Ready. Start the relay GUI and the game inside the remote window.")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    """Print the report. Return 0 when the setup is ready, else 1."""
    parser = argparse.ArgumentParser(
        prog="python -m ass_radar.relay.second_desktop",
        description="Check the setup for a second Windows desktop (radar plus game).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the report as JSON instead of text",
    )
    args = parser.parse_args(argv)
    report = check_second_desktop()
    if args.json:
        print(json.dumps(asdict(report), default=str, indent=2))
    else:
        for line in format_report(report):
            print(line)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

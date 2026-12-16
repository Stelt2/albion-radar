"""Headless tests for the second-desktop setup check.

The tests do not read this machine. A fake command runner returns the output of
``sc query`` and ``reg query``, the session count is given as an argument, and
the .ini file is temporary.
"""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ass_radar.relay.second_desktop import (
    SecondDesktopReport,
    check_second_desktop,
    format_report,
    ini_supports_version,
    main,
)

BUILD = "22631"
VERSION = "10.0.22631.4317"
RUNNING = "        STATE              : 4  RUNNING\n"
STOPPED = "        STATE              : 1  STOPPED\n"
INI_TEXT = f"[10.0.{BUILD}.4317]\nLocalOnly=0\n\n[10.0.19041.1234]\nLocalOnly=0\n"
POWERSHELL = (
    "powershell.exe -NoProfile -NonInteractive -Command "
    "(Get-Item -LiteralPath (Join-Path $env:SystemRoot 'System32\\termsrv.dll')).VersionInfo.FileVersion"
)
class FakeRunner:
    """Return fixed output per command, keyed by the joined command text."""

    def __init__(self, table: dict[str, str]) -> None:
        self.table = table
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> str:
        self.commands.append(command)
        return self.table.get(" ".join(command), "")


def ready_table(**overrides: str) -> dict[str, str]:
    table = {
        "sc.exe query rdpwrap": RUNNING,
        "sc.exe query TermService": RUNNING,
        "reg.exe query HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion /v CurrentBuild": (
            "HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\n"
            f"    CurrentBuild    REG_SZ    {BUILD}\n"
        ),
        POWERSHELL: VERSION + "\n",
    }
    table.update(overrides)
    return table


class SecondDesktopCheckTests(unittest.TestCase):
    def _ini(self, text: str = INI_TEXT) -> list[Path]:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "rdpwrap.ini"
        path.write_text(text, encoding="utf-8")
        return [path]

    def check(self, runner: FakeRunner, **kwargs):
        return check_second_desktop(
            runner,
            platform="win32",
            remote_session=kwargs.pop("remote_session", True),
            screen_size=kwargs.pop("screen_size", (1920, 1080)),
            session_count=kwargs.pop("session_count", 2),
            ini_paths=kwargs.pop("ini_paths", self._ini()),
            **kwargs,
        )

    def test_ready_setup_has_no_problem(self) -> None:
        report = self.check(FakeRunner(ready_table()))
        self.assertIsInstance(report, SecondDesktopReport)
        self.assertTrue(report.ok, report.problems)
        self.assertTrue(report.rdp_wrapper_running)
        self.assertTrue(report.build_supported)
        self.assertEqual(report.termsrv_version, VERSION)
        self.assertEqual(report.version_key, VERSION)
        self.assertEqual(report.session_count, 2)
        self.assertEqual(report.problems, [])

    def test_missing_wrapper_names_the_install(self) -> None:
        report = self.check(FakeRunner(ready_table(**{"sc.exe query rdpwrap": ""})))
        self.assertFalse(report.ok)
        self.assertFalse(report.rdp_wrapper_installed)
        self.assertTrue(any("RDP Wrapper CnC" in item for item in report.problems))

    def test_stopped_wrapper_gives_the_start_command(self) -> None:
        report = self.check(FakeRunner(ready_table(**{"sc.exe query rdpwrap": STOPPED})))
        self.assertTrue(report.rdp_wrapper_installed)
        self.assertFalse(report.rdp_wrapper_running)
        self.assertTrue(any("sc start rdpwrap" in item for item in report.problems))

    def test_missing_ini_is_reported(self) -> None:
        report = self.check(FakeRunner(ready_table()), ini_paths=[Path("no such.ini")])
        self.assertIsNone(report.ini_path)
        self.assertTrue(any("rdpwrap.ini was not found" in item for item in report.problems))

    def test_build_without_ini_entry_is_reported(self) -> None:
        report = self.check(FakeRunner(ready_table()), ini_paths=self._ini("[10.0.9999]\n"))
        self.assertFalse(report.build_supported)
        self.assertTrue(any(VERSION in item for item in report.problems))

    def test_family_section_only_is_not_enough(self) -> None:
        report = self.check(FakeRunner(ready_table()), ini_paths=self._ini(f"[10.0.{BUILD}]\n"))
        self.assertFalse(report.build_supported)
        self.assertTrue(any(VERSION in item for item in report.problems))

    def test_registry_build_is_used_when_the_file_version_is_unknown(self) -> None:
        report = self.check(
            FakeRunner(ready_table(**{POWERSHELL: ""})), ini_paths=self._ini(f"[10.0.{BUILD}]\n")
        )
        self.assertIsNone(report.termsrv_version)
        self.assertEqual(report.version_key, f"10.0.{BUILD}")
        self.assertTrue(report.build_supported)

    def test_stopped_term_service_is_reported(self) -> None:
        report = self.check(FakeRunner(ready_table(**{"sc.exe query TermService": ""})))
        self.assertFalse(report.term_service_running)
        self.assertTrue(any("TermService" in item for item in report.problems))

    def test_one_session_needs_the_rdp_logon(self) -> None:
        report = self.check(FakeRunner(ready_table()), session_count=1)
        self.assertEqual(report.session_count, 1)
        self.assertTrue(any("Only 1 Windows session is active" in item for item in report.problems))
        self.assertTrue(any("127.0.0.2" in item for item in report.problems))

    def test_no_session_is_reported(self) -> None:
        report = self.check(FakeRunner(ready_table()), session_count=0)
        self.assertTrue(any("No Windows session is active" in item for item in report.problems))

    def test_unknown_session_count_is_not_a_problem(self) -> None:
        with patch(
            "ass_radar.relay.second_desktop.detect_active_sessions", return_value=None
        ):
            report = check_second_desktop(
                FakeRunner(ready_table()),
                platform="win32",
                remote_session=True,
                screen_size=(1920, 1080),
                ini_paths=self._ini(),
            )
        self.assertIsNone(report.session_count)
        self.assertTrue(report.ok, report.problems)
        self.assertIn("Active Windows sessions: unknown", format_report(report))

    def test_local_desktop_is_reported(self) -> None:
        report = self.check(FakeRunner(ready_table()), remote_session=False)
        self.assertFalse(report.remote_session)
        self.assertTrue(any("Remote Desktop session" in item for item in report.problems))

    def test_wrong_remote_screen_size_is_reported(self) -> None:
        report = self.check(FakeRunner(ready_table()), screen_size=(1280, 720))
        self.assertTrue(any("1920x1080" in item for item in report.problems))

    def test_other_system_stops_early(self) -> None:
        runner = FakeRunner(ready_table())
        report = check_second_desktop(runner, platform="linux")
        self.assertFalse(report.windows)
        self.assertEqual(len(report.problems), 1)
        self.assertIn("needs Windows", report.problems[0])
        self.assertEqual(runner.commands, [])

    def test_format_report_shows_ready_or_problems(self) -> None:
        ready = format_report(self.check(FakeRunner(ready_table())))
        self.assertIn("Ready.", ready[-1])
        self.assertIn("Active Windows sessions: 2", ready)
        broken = format_report(
            self.check(FakeRunner(ready_table(**{"sc.exe query rdpwrap": ""})))
        )
        self.assertTrue(any(line.startswith("Problems (") for line in broken))
        self.assertTrue(any(line.startswith("- ") for line in broken))

    def test_main_exit_codes(self) -> None:
        with patch(
            "ass_radar.relay.second_desktop.check_second_desktop",
            return_value=SecondDesktopReport(problems=["x"]),
        ):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                self.assertEqual(main([]), 1)
            self.assertIn("- x", buffer.getvalue())
        with patch(
            "ass_radar.relay.second_desktop.check_second_desktop",
            return_value=SecondDesktopReport(problems=[]),
        ):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                self.assertEqual(main([]), 0)
            self.assertIn("Ready.", buffer.getvalue())


class IniVersionTests(unittest.TestCase):
    def test_version_section_match(self) -> None:
        self.assertTrue(ini_supports_version(INI_TEXT, VERSION))
        self.assertTrue(ini_supports_version(f"[{VERSION}-SLInit]\n", VERSION))
        self.assertFalse(ini_supports_version(INI_TEXT, "10.0.22000.1"))
        self.assertFalse(ini_supports_version(INI_TEXT, ""))

    def test_family_only_section_does_not_match_the_full_version(self) -> None:
        self.assertFalse(ini_supports_version(f"[10.0.{BUILD}]\n", VERSION))
        self.assertTrue(ini_supports_version(INI_TEXT, f"10.0.{BUILD}"))

    def test_match_is_not_a_prefix(self) -> None:
        self.assertFalse(ini_supports_version("[10.0.19041.12345]\n", "10.0.19041.1234"))


if __name__ == "__main__":
    unittest.main()

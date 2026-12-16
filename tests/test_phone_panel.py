"""Tests for the phone control panel.

Every test starts a real panel on a free port (``port=0``) and talks to it
over loopback, so the cookie, the status codes and the form parsing are the
real ones. The app is a fake that records the calls it gets.

No test opens the fixed port 8765, so no test touches the user's firewall.
"""

import http.client
import json
import unittest
from typing import Any
from urllib.parse import urlencode

from ass_radar.relay.gui import RadarGui
from ass_radar.relay.phone_panel import (
    PANEL_ACTIONS,
    PANEL_PORT,
    PANEL_REPLIES,
    PhonePanel,
    lan_ip,
    normalize_panel_pin,
)

PIN = "1234"

# The state that lets each action run. An action does nothing when its own
# switch already has the value the action sets.
ALLOWED_STATE: dict[str, dict[str, Any]] = {
    "start_auto_move": {},
    "stop": {"auto_move": True},
    "repath": {},
    "overlay_on": {"overlay": False},
    "overlay_off": {"overlay": True},
    "player_alert_on": {"player_alert": False},
    "player_alert_off": {"player_alert": True},
    "rare_alert_on": {"rare_alert": False},
    "rare_alert_off": {"rare_alert": True},
    "require_mount_on": {"require_mount": False},
    "require_mount_off": {"require_mount": True},
}


class FakeApp:
    """Stand-in for ``RadarGui``: records each press, keeps a plain state."""

    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.calls: list[str] = []
        self.state: dict[str, Any] = {
            "status": "waiting",
            "session": "0 s",
            "rate": "-",
            "players": 0,
            "auto_move": False,
            "overlay": False,
            "player_alert": True,
            "rare_alert": False,
            "require_mount": True,
        }
        if state:
            self.state.update(state)

    def panel_state(self) -> dict[str, Any]:
        return dict(self.state)

    def panel_action(self, action: str) -> str:
        self.calls.append(action)
        return ""


class FakeRoot:
    """Tk root that only records what the main thread would run."""

    def __init__(self) -> None:
        self.queued: list[tuple[int, Any]] = []

    def after(self, delay: int, func: Any) -> str:
        self.queued.append((delay, func))
        return "after-1"


class PanelTestCase(unittest.TestCase):
    """Start a panel on a free port and talk to it over loopback."""

    def setUp(self) -> None:
        self.app = FakeApp()
        self.now = [1000.0]
        self.panel = PhonePanel(
            self.app, pin=PIN, port=0, clock=lambda: self.now[0]
        )
        self.panel.start()
        self.addCleanup(self.panel.stop)

    def request(
        self,
        method: str,
        path: str,
        *,
        form: dict[str, str] | None = None,
        cookie: str = "",
    ) -> tuple[int, Any, str]:
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.panel.port, timeout=5
        )
        try:
            headers: dict[str, str] = {}
            body = None
            if form is not None:
                body = urlencode(form)
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            if cookie:
                headers["Cookie"] = cookie
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response, response.read().decode("utf-8")
        finally:
            connection.close()

    def login(self, pin: str = PIN) -> tuple[int, Any, str]:
        return self.request("POST", "/login", form={"pin": pin})

    def open_panel(self) -> str:
        """Return the cookie of a logged in browser."""
        status, response, _body = self.login()
        self.assertEqual(status, 303)
        header = response.getheader("Set-Cookie") or ""
        self.assertTrue(header.startswith("panel_session="))
        return header.split(";")[0]


class PinGateTests(PanelTestCase):
    def test_the_page_asks_for_the_pin_first(self) -> None:
        status, response, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn('type="password"', body)
        self.assertNotIn("Start auto move", body)
        self.assertNotIn("Repath", body)
        self.assertEqual(response.getheader("Set-Cookie"), None)

    def test_the_pin_is_not_in_the_page_before_login(self) -> None:
        _status, _response, body = self.request("GET", "/")
        self.assertNotIn(PIN, body)

    def test_the_pin_is_not_in_the_page_after_login(self) -> None:
        cookie = self.open_panel()
        _status, _response, body = self.request("GET", "/", cookie=cookie)
        self.assertNotIn(PIN, body)

    def test_the_right_pin_opens_the_controls(self) -> None:
        cookie = self.open_panel()
        status, _response, body = self.request("GET", "/", cookie=cookie)
        self.assertEqual(status, 200)
        for label in (
            "Start auto move",
            "Stop",
            "Repath",
            "Floating overlay",
            "Player alert",
            "Rare node alert",
            "Require mount to walk",
        ):
            self.assertIn(label, body)

    def test_the_state_needs_the_cookie(self) -> None:
        status, _response, _body = self.request("GET", "/state.json")
        self.assertEqual(status, 401)
        cookie = self.open_panel()
        status, _response, body = self.request(
            "GET", "/state.json", cookie=cookie
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "waiting")

    def test_an_action_needs_the_cookie(self) -> None:
        status, _response, _body = self.request(
            "POST", "/action", form={"action": "repath"}
        )
        self.assertEqual(status, 401)
        self.assertEqual(self.app.calls, [])


class WrongPinTests(PanelTestCase):
    def test_a_wrong_pin_is_refused(self) -> None:
        status, response, body = self.login("9999")
        self.assertEqual(status, 401)
        self.assertIn("wrong PIN", body)
        self.assertEqual(response.getheader("Set-Cookie"), None)
        self.assertEqual(self.app.calls, [])

    def test_three_wrong_tries_then_a_wait(self) -> None:
        for _ in range(2):
            status, _response, _body = self.login("9999")
            self.assertEqual(status, 401)
        status, _response, body = self.login("9999")
        self.assertEqual(status, 429)
        self.assertIn("wait 30 seconds", body)
        self.now[0] += 5.0
        status, response, body = self.login(PIN)
        self.assertEqual(status, 429)
        self.assertEqual(response.getheader("Set-Cookie"), None)
        self.assertIn("wait", body)

    def test_the_wait_ends_after_thirty_seconds(self) -> None:
        for _ in range(3):
            self.login("9999")
        self.now[0] += 31.0
        status, response, _body = self.login(PIN)
        self.assertEqual(status, 303)
        self.assertIsNotNone(response.getheader("Set-Cookie"))

    def test_a_wrong_try_counts_down(self) -> None:
        _status, _response, body = self.login("0000")
        self.assertIn("2 tries left", body)


class ActionTests(PanelTestCase):
    def press(self, action: str, state: dict[str, Any] | None = None) -> str:
        if state is not None:
            self.app.state.update(state)
        cookie = self.open_panel()
        status, _response, body = self.request(
            "POST", "/action", form={"action": action}, cookie=cookie
        )
        self.assertEqual(status, 200)
        return body

    def test_each_allowed_action_reaches_the_app_once(self) -> None:
        for action in PANEL_ACTIONS:
            with self.subTest(action=action):
                self.app.calls.clear()
                self.app.state = FakeApp(ALLOWED_STATE[action]).state
                body = self.press(action)
                self.assertEqual(self.app.calls, [action])
                self.assertEqual(body, PANEL_REPLIES[action])

    def test_every_action_has_a_reply(self) -> None:
        for action in PANEL_ACTIONS:
            self.assertTrue(PANEL_REPLIES[action].strip())

    def test_a_press_while_auto_move_runs_is_harmless(self) -> None:
        body = self.press("start_auto_move", {"auto_move": True})
        self.assertEqual(self.app.calls, [])
        self.assertIn("already running", body)

    def test_a_stop_while_auto_move_is_off_is_harmless(self) -> None:
        body = self.press("stop", {"auto_move": False})
        self.assertEqual(self.app.calls, [])
        self.assertIn("not running", body)

    def test_a_switch_already_set_is_harmless(self) -> None:
        body = self.press("overlay_off", {"overlay": False})
        self.assertEqual(self.app.calls, [])
        self.assertIn("already off", body)

    def test_an_unknown_action_is_refused(self) -> None:
        cookie = self.open_panel()
        status, _response, _body = self.request(
            "POST", "/action", form={"action": "restart_app"}, cookie=cookie
        )
        self.assertEqual(status, 400)
        self.assertEqual(self.app.calls, [])

    def test_the_app_reply_reaches_the_page(self) -> None:
        self.app.panel_action = lambda action: "custom reply"
        body = self.press("repath")
        self.assertEqual(body, "custom reply")


class PathTests(PanelTestCase):
    def test_an_unknown_path_is_404(self) -> None:
        for path in (
            "/settings.json",
            "/secrets",
            "/../settings.json",
            "/etc/passwd",
            "/state",
            "/action",
        ):
            with self.subTest(path=path):
                status, _response, _body = self.request("GET", path)
                self.assertEqual(status, 404)

    def test_an_unknown_post_path_is_404(self) -> None:
        status, _response, _body = self.request(
            "POST", "/upload", form={"file": "x"}
        )
        self.assertEqual(status, 404)

    def test_only_the_panel_port_is_used(self) -> None:
        self.assertEqual(PANEL_PORT, 8765)

    def test_the_url_names_the_port(self) -> None:
        self.assertTrue(self.panel.url.startswith("http://"))
        self.assertTrue(self.panel.url.endswith(f":{self.panel.port}"))


class PinHelpTests(unittest.TestCase):
    def test_only_four_digits_are_a_pin(self) -> None:
        self.assertEqual(normalize_panel_pin("1234"), "1234")
        self.assertEqual(normalize_panel_pin(" 4321 "), "4321")
        for bad in ("123", "12345", "abcd", "", None, 1234):
            self.assertEqual(normalize_panel_pin(bad), "")

    def test_the_lan_address_is_not_a_hardcoded_value(self) -> None:
        address = lan_ip()
        self.assertIsInstance(address, str)
        self.assertGreater(len(address), 0)


class MainThreadTests(unittest.TestCase):
    """A press must reach the window through ``after(0, ...)``."""

    def test_a_press_is_queued_on_the_main_thread(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        gui._root = FakeRoot()
        gui.recompute_path = lambda: setattr(gui, "repath_calls", 1)
        gui._update_panel_state = lambda: None

        reply = RadarGui.panel_action(gui, "repath")
        self.assertEqual(reply, PANEL_REPLIES["repath"])
        self.assertEqual(len(gui._root.queued), 1)
        delay, func = gui._root.queued[0]
        self.assertEqual(delay, 0)
        func()
        self.assertEqual(gui.repath_calls, 1)

    def test_a_running_start_is_not_queued(self) -> None:
        gui = RadarGui.__new__(RadarGui)
        gui._root = FakeRoot()
        gui._auto_move_enabled = True
        gui._update_panel_state = lambda: None
        gui.toggle_auto_move = lambda: setattr(gui, "toggled", True)

        RadarGui._run_panel_action(gui, "start_auto_move")
        self.assertFalse(getattr(gui, "toggled", False))

    def test_a_root_that_rejects_a_cross_thread_call_returns_a_reply(self) -> None:
        class BadRoot:
            def after(self, *_args: Any) -> str:
                raise RuntimeError("main thread is not in main loop")

        gui = RadarGui.__new__(RadarGui)
        gui._root = BadRoot()
        self.assertEqual(
            RadarGui.panel_action(gui, "stop"), "the window is closing"
        )


if __name__ == "__main__":
    unittest.main()

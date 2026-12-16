"""Phone control panel: one dark page on the local network.

The panel is off by default. When the ``Phone panel`` switch is on, the GUI
starts a small HTTP server on port 8765 with the standard library only. A phone
on the same wifi opens the address, types a 4 digit PIN once, and keeps a
cookie. The page shows the session state and the main controls.

The server never touches Tk. Each press is handed to the app object with
``app.panel_action(action)``, and the app queues it for its main thread. The app
also supplies ``app.panel_state()``, a plain dict that is safe to read from the
server thread.

Only the listed actions exist. No file is served and no setting is dumped.
"""

from __future__ import annotations

import json
import math
import secrets
import socket
import threading
import time
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping, NamedTuple
from urllib.parse import parse_qs, urlparse

PANEL_PORT = 8765
COOKIE_NAME = "panel_session"
PIN_LENGTH = 4
MAX_TRIES = 3
LOCKOUT_SECONDS = 30.0
SESSION_COOKIE_MAX_AGE = 86400
MAX_SESSIONS = 32
MAX_BODY_BYTES = 2048
STOP_TIMEOUT_SECONDS = 5.0
PROBE_TIMEOUT_SECONDS = 0.5

# Every action the page may ask for. Nothing else reaches the app.
PANEL_ACTIONS: tuple[str, ...] = (
    "start_auto_move",
    "stop",
    "repath",
    "overlay_on",
    "overlay_off",
    "player_alert_on",
    "player_alert_off",
    "rare_alert_on",
    "rare_alert_off",
    "require_mount_on",
    "require_mount_off",
)

PANEL_REPLIES: dict[str, str] = {
    "start_auto_move": "auto move started",
    "stop": "auto move stopped",
    "repath": "path recalculated",
    "overlay_on": "overlay on",
    "overlay_off": "overlay off",
    "player_alert_on": "player alert on",
    "player_alert_off": "player alert off",
    "rare_alert_on": "rare node alert on",
    "rare_alert_off": "rare node alert off",
    "require_mount_on": "require mount to walk on",
    "require_mount_off": "require mount to walk off",
}

# The state each action sets. An action only runs when that state is not there
# yet; the reply then says so, and the app is not called. This keeps a second
# "start auto move" from stopping the run.
ACTION_NEEDS: dict[str, tuple[str, bool]] = {
    "start_auto_move": ("auto_move", True),
    "stop": ("auto_move", False),
    "overlay_on": ("overlay", True),
    "overlay_off": ("overlay", False),
    "player_alert_on": ("player_alert", True),
    "player_alert_off": ("player_alert", False),
    "rare_alert_on": ("rare_alert", True),
    "rare_alert_off": ("rare_alert", False),
    "require_mount_on": ("require_mount", True),
    "require_mount_off": ("require_mount", False),
}

ACTION_SKIP_REPLIES: dict[str, str] = {
    "start_auto_move": "auto move is already running",
    "stop": "auto move is not running",
    "overlay_on": "overlay is already on",
    "overlay_off": "overlay is already off",
    "player_alert_on": "player alert is already on",
    "player_alert_off": "player alert is already off",
    "rare_alert_on": "rare node alert is already on",
    "rare_alert_off": "rare node alert is already off",
    "require_mount_on": "require mount to walk is already on",
    "require_mount_off": "require mount to walk is already off",
}


def normalize_panel_pin(value: Any) -> str:
    """Return a 4 digit PIN, or an empty string when the value is not one."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if len(text) != PIN_LENGTH or not text.isdigit():
        return ""
    return text


def lan_ip() -> str:
    """Return this machine's local network address.

    A UDP connect reads the address the local route would use. It sends no
    packet. When that fails, the host name is resolved, and loopback is the
    last answer.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.settimeout(PROBE_TIMEOUT_SECONDS)
        probe.connect(("8.8.8.8", 80))
        address = str(probe.getsockname()[0])
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass
    finally:
        probe.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = str(info[4][0])
            if not address.startswith("127."):
                return address
    except OSError:
        pass
    return "127.0.0.1"


class LoginResult(NamedTuple):
    """The answer to one PIN try."""

    accepted: bool
    message: str
    blocked: bool = False


class PhonePanel:
    """The HTTP server behind the phone page.

    ``app`` needs two methods:

    ``panel_state()``
        A plain dict with the values the page shows.
    ``panel_action(action)``
        Run one allowed action, and return a short reply. The app must put its
        own work on its main thread; the server thread never touches Tk.
    """

    def __init__(
        self,
        app: Any,
        *,
        pin: str = "",
        port: int = PANEL_PORT,
        host: str = "",
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._app = app
        self.pin = str(pin)
        self._port = int(port)
        self._host = host
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._sessions: set[str] = set()
        self._tries: dict[str, tuple[int, float]] = {}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        """Say whether the server is up."""
        return self._server is not None

    @property
    def port(self) -> int:
        """Return the bound port. It differs from the request only in tests."""
        return self._port

    @property
    def url(self) -> str:
        """Return the address to type on the phone."""
        return f"http://{lan_ip()}:{self._port}"

    def start(self) -> None:
        """Bind the port and serve on a daemon thread."""
        if self._server is not None:
            return
        server = _PanelServer((self._host, self._port), _PanelHandler)
        server.panel = self
        self._port = int(server.server_address[1])
        thread = threading.Thread(
            target=server.serve_forever, name="phone-panel", daemon=True
        )
        self._server = server
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        """Stop the server and drop every session. Safe to call twice."""
        server, thread = self._server, self._thread
        self._server = None
        self._thread = None
        with self._lock:
            self._sessions.clear()
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=STOP_TIMEOUT_SECONDS)

    def login(self, client_ip: str, pin: str) -> LoginResult:
        """Check one PIN try, and count a wrong try against the client."""
        now = self._clock()
        with self._lock:
            tries, blocked_until = self._tries.get(str(client_ip), (0, 0.0))
            if blocked_until and now < blocked_until:
                return LoginResult(False, self._wait_text(blocked_until - now), True)
            if blocked_until:
                # The wait is over: the tries count starts again.
                tries = 0
            if self._pin_ok(pin):
                self._tries.pop(str(client_ip), None)
                if len(self._sessions) >= MAX_SESSIONS:
                    self._sessions.clear()
                token = secrets.token_urlsafe(24)
                self._sessions.add(token)
                return LoginResult(True, token)
            tries += 1
            if tries >= MAX_TRIES:
                self._tries[str(client_ip)] = (0, now + LOCKOUT_SECONDS)
                return LoginResult(
                    False, self._wait_text(LOCKOUT_SECONDS), True
                )
            self._tries[str(client_ip)] = (tries, 0.0)
            left = MAX_TRIES - tries
            return LoginResult(
                False, f"wrong PIN, {left} {'try' if left == 1 else 'tries'} left"
            )

    def is_authorized(self, token: str) -> bool:
        """Say whether a cookie token opened the page before."""
        if not token:
            return False
        with self._lock:
            return token in self._sessions

    def press(self, action: str) -> str:
        """Run one allowed action, and return the short reply for the page."""
        if action not in PANEL_ACTIONS:
            return "unknown action"
        need = ACTION_NEEDS.get(action)
        if need is not None:
            key, wanted = need
            if bool(self._state().get(key)) == wanted:
                return ACTION_SKIP_REPLIES[action]
        try:
            reply = self._app.panel_action(action)
        except Exception:  # noqa: BLE001 - the page must stay up
            return "the app did not accept the press"
        if isinstance(reply, str) and reply:
            return reply
        return PANEL_REPLIES[action]

    def _state(self) -> dict[str, Any]:
        """Return a copy of the app state, or an empty dict."""
        try:
            state = self._app.panel_state()
        except Exception:  # noqa: BLE001 - the page must stay up
            return {}
        if not isinstance(state, Mapping):
            return {}
        return dict(state)

    def _pin_ok(self, given: str) -> bool:
        """Compare a typed PIN with the saved one, in constant time."""
        saved = normalize_panel_pin(self.pin)
        if not saved:
            return False
        return secrets.compare_digest(str(given).strip(), saved)

    @staticmethod
    def _wait_text(seconds: float) -> str:
        """Return the text for a wait of at least one second."""
        return f"too many tries, wait {max(1, int(math.ceil(seconds)))} seconds"


class _PanelServer(ThreadingHTTPServer):
    """One server per panel. The handler reads ``panel`` from here."""

    daemon_threads = True
    allow_reuse_address = True

    panel: "PhonePanel"


class _PanelHandler(BaseHTTPRequestHandler):
    """Serve the page, the state block and the actions. Nothing else."""

    server_version = "PhonePanel/1.0"
    sys_version = ""

    server: _PanelServer

    # The only paths the panel answers.
    def do_GET(self) -> None:  # noqa: N802 - the name is set by http.server
        path = urlparse(self.path).path
        if path == "/":
            self._page()
        elif path == "/state.json":
            self._state()
        else:
            self._send_text(HTTPStatus.NOT_FOUND, "not found")

    def do_POST(self) -> None:  # noqa: N802 - the name is set by http.server
        path = urlparse(self.path).path
        if path == "/login":
            self._login()
        elif path == "/action":
            self._action()
        else:
            self._send_text(HTTPStatus.NOT_FOUND, "not found")

    def log_message(self, format: str, *args: Any) -> None:
        """Keep the server quiet; the app shows its own status."""
        return

    def _page(self) -> None:
        if not self._authorized():
            self._send_html(HTTPStatus.OK, _login_html(""))
            return
        self._send_html(HTTPStatus.OK, _panel_html())

    def _state(self) -> None:
        if not self._authorized():
            self._send_text(HTTPStatus.UNAUTHORIZED, "log in first")
            return
        self._send(
            HTTPStatus.OK,
            json.dumps(self.server.panel._state(), sort_keys=True),
            "application/json; charset=utf-8",
        )

    def _login(self) -> None:
        form = self._read_form()
        result = self.server.panel.login(self._client_ip(), form.get("pin", ""))
        if not result.accepted:
            status = (
                HTTPStatus.TOO_MANY_REQUESTS if result.blocked else HTTPStatus.UNAUTHORIZED
            )
            self._send_html(status, _login_html(result.message))
            return
        cookie = (
            f"{COOKIE_NAME}={result.message}; Path=/; HttpOnly; "
            f"SameSite=Strict; Max-Age={SESSION_COOKIE_MAX_AGE}"
        )
        self._send(
            HTTPStatus.SEE_OTHER,
            "",
            "text/html; charset=utf-8",
            headers={"Location": "/", "Set-Cookie": cookie},
        )

    def _action(self) -> None:
        if not self._authorized():
            self._send_text(HTTPStatus.UNAUTHORIZED, "log in first")
            return
        action = self._read_form().get("action", "")
        if action not in PANEL_ACTIONS:
            self._send_text(HTTPStatus.BAD_REQUEST, "unknown action")
            return
        self._send_text(HTTPStatus.OK, self.server.panel.press(action))

    def _authorized(self) -> bool:
        return self.server.panel.is_authorized(self._token())

    def _token(self) -> str:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return ""
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except CookieError:
            return ""
        morsel = cookie.get(COOKIE_NAME)
        return morsel.value if morsel is not None else ""

    def _client_ip(self) -> str:
        try:
            return str(self.client_address[0])
        except (IndexError, TypeError):
            return "unknown"

    def _read_form(self) -> dict[str, str]:
        """Read a small form body. A bigger or unreadable body is empty."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return {}
        if length <= 0 or length > MAX_BODY_BYTES:
            return {}
        raw = self.rfile.read(length)
        try:
            values = parse_qs(
                raw.decode("utf-8", "replace"),
                keep_blank_values=True,
                max_num_fields=8,
            )
        except ValueError:
            return {}
        return {key: items[0] for key, items in values.items() if items}

    def _send_html(self, status: HTTPStatus, body: str) -> None:
        self._send(status, body, "text/html; charset=utf-8")

    def _send_text(self, status: HTTPStatus, body: str) -> None:
        self._send(status, body, "text/plain; charset=utf-8")

    def _send(
        self,
        status: HTTPStatus,
        body: str,
        content_type: str,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        data = body.encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


_STYLE = """
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:#08070A;color:#EBE8F0;
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
body{padding:14px 14px 28px;max-width:520px;margin:0 auto}
header{display:flex;align-items:baseline;gap:10px;padding:6px 2px 14px}
h1{margin:0;font-size:17px;letter-spacing:.14em;font-weight:600}
header .sub{color:#6C6676;font-size:11px;letter-spacing:.08em;text-transform:uppercase}
.card{background:#111014;border:1px solid #1A171F;border-radius:16px;padding:14px;
margin-bottom:12px}
.label{display:block;color:#6C6676;font-size:10px;letter-spacing:.1em;
text-transform:uppercase;margin-bottom:3px}
.value{font-family:Consolas,ui-monospace,monospace;font-size:14px}
#status{margin:0 0 12px;color:#D7D2E0;font-size:13px;line-height:1.45;
word-break:break-word}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px 8px}
.on{color:#4ADE80}
.off{color:#9E98A9}
button{display:block;width:100%;padding:14px;border-radius:12px;
border:1px solid #27242E;background:#151418;color:#EBE8F0;font-size:15px;
font-weight:600;margin:0 0 9px;cursor:pointer}
button.primary{background:#D946EF;border-color:#D946EF;color:#1B0424}
button:active{opacity:.75}
button:last-child{margin-bottom:0}
.reply{margin:11px 0 0;color:#9E98A9;font-size:12px;min-height:16px}
.switch{display:flex;align-items:center;justify-content:space-between;
padding:11px 0;border-bottom:1px solid #1A171F;font-size:14px}
.switch:last-child{border-bottom:0;padding-bottom:2px}
input[type=checkbox]{appearance:none;-webkit-appearance:none;width:46px;
height:26px;border-radius:999px;background:#221B2A;border:1px solid #27242E;
position:relative;margin:0;flex:none;cursor:pointer}
input[type=checkbox]:checked{background:#D946EF;border-color:#D946EF}
input[type=checkbox]::after{content:"";position:absolute;top:3px;left:3px;
width:18px;height:18px;border-radius:50%;background:#EBE8F0}
input[type=checkbox]:checked::after{left:23px;background:#1B0424}
form{margin:0}
input[type=password]{width:100%;padding:14px;border-radius:12px;
border:1px solid #27242E;background:#151418;color:#EBE8F0;font-size:22px;
letter-spacing:.4em;text-align:center;font-family:Consolas,ui-monospace,monospace;
margin:8px 0 12px}
.note{color:#6C6676;font-size:12px;line-height:1.5;margin:10px 0 0}
.warn{color:#F43F5E;font-size:13px;margin:0 0 6px}
"""

_SWITCH_SCRIPT = """
<script>
function field(id, text){var el=document.getElementById(id);if(el)el.textContent=text;}
function refresh(){
  fetch('/state.json',{cache:'no-store'}).then(function(res){
    if(res.status===401){location.href='/';return null;}
    return res.ok?res.json():null;
  }).then(function(s){
    if(!s)return;
    field('status',s.status||'waiting for radar packets');
    field('session',s.session||'-');
    field('rate',s.rate||'-');
    field('players',String(s.players===0?'0':(s.players||'-')));
    var auto=document.getElementById('auto');
    if(auto){auto.textContent=s.auto_move?'running':'off';
      auto.className=s.auto_move?'value on':'value off';}
    ['overlay','player_alert','rare_alert','require_mount'].forEach(function(key){
      var box=document.getElementById(key);
      if(box)box.checked=Boolean(s[key]);
    });
  }).catch(function(){});
}
function press(action){
  fetch('/action',{method:'POST',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:'action='+encodeURIComponent(action)}).then(function(res){
    if(res.status===401){location.href='/';return '';}
    return res.text();
  }).then(function(text){
    field('reply',text||'sent');
    refresh();
  }).catch(function(){field('reply','no answer from the app');});
}
document.querySelectorAll('button[data-action]').forEach(function(button){
  button.addEventListener('click',function(){press(button.dataset.action);});
});
document.querySelectorAll('input[data-on]').forEach(function(box){
  box.addEventListener('change',function(){
    press(box.checked?box.dataset.on:box.dataset.off);
  });
});
refresh();
setInterval(refresh,2000);
</script>
"""


def _login_html(message: str) -> str:
    """Return the PIN page. It holds no PIN and no control."""
    notice = ""
    if message:
        notice = f'<p class="warn">{_escape(message)}</p>'
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>ASS RADAR phone panel</title><style>"
        + _STYLE
        + "</style></head><body><header><h1>ASS RADAR</h1>"
        "<span class=\"sub\">phone panel</span></header>"
        "<section class=\"card\"><p class=\"label\">4 digit PIN</p>"
        + notice
        + "<form method=\"post\" action=\"/login\">"
        "<input id=\"pin\" name=\"pin\" type=\"password\" inputmode=\"numeric\" "
        "autocomplete=\"off\" maxlength=\"4\" pattern=\"[0-9]{4}\" required autofocus>"
        "<button class=\"primary\" type=\"submit\">Open the panel</button></form>"
        "<p class=\"note\">Type the PIN from the app. It is asked once per browser."
        "</p></section></body></html>"
    )


def _panel_html() -> str:
    """Return the control page. It holds no PIN and no secret."""
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>ASS RADAR phone panel</title><style>"
        + _STYLE
        + "</style></head><body><header><h1>ASS RADAR</h1>"
        "<span class=\"sub\">phone panel</span></header>"
        "<section class=\"card\">"
        "<p id=\"status\">waiting for radar packets</p>"
        "<div class=\"grid\">"
        "<div><span class=\"label\">Session</span><span class=\"value\" "
        "id=\"session\">-</span></div>"
        "<div><span class=\"label\">Items / hour</span><span class=\"value\" "
        "id=\"rate\">-</span></div>"
        "<div><span class=\"label\">Players</span><span class=\"value\" "
        "id=\"players\">-</span></div>"
        "<div><span class=\"label\">Auto move</span><span class=\"value off\" "
        "id=\"auto\">off</span></div>"
        "</div></section>"
        "<section class=\"card\">"
        "<button class=\"primary\" data-action=\"start_auto_move\">Start auto move</button>"
        "<button data-action=\"stop\">Stop</button>"
        "<button data-action=\"repath\">Repath</button>"
        "<p class=\"reply\" id=\"reply\">ready</p></section>"
        "<section class=\"card\">"
        "<label class=\"switch\"><span>Floating overlay</span>"
        "<input type=\"checkbox\" id=\"overlay\" data-on=\"overlay_on\" "
        "data-off=\"overlay_off\"></label>"
        "<label class=\"switch\"><span>Player alert</span>"
        "<input type=\"checkbox\" id=\"player_alert\" data-on=\"player_alert_on\" "
        "data-off=\"player_alert_off\"></label>"
        "<label class=\"switch\"><span>Rare node alert</span>"
        "<input type=\"checkbox\" id=\"rare_alert\" data-on=\"rare_alert_on\" "
        "data-off=\"rare_alert_off\"></label>"
        "<label class=\"switch\"><span>Require mount to walk</span>"
        "<input type=\"checkbox\" id=\"require_mount\" data-on=\"require_mount_on\" "
        "data-off=\"require_mount_off\"></label>"
        "</section>" + _SWITCH_SCRIPT + "</body></html>"
    )


def _escape(text: str) -> str:
    """Escape a short message for the page."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )

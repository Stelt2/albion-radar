from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal

from ass_radar.mobile_core import AndroidPhotonAdapter
from ass_radar.relay.processor import RelayPhotonProcessor

ClientAddress = tuple[Any, ...]
OutputMode = Literal["human", "snapshot", "raw"]


def item_event_logger(path: pathlib.Path) -> Callable[[dict[str, Any]], None]:
    """Return a callback that writes item related events to ``path``."""
    try:
        handle = path.open("a", encoding="utf-8", buffering=1)
    except OSError as exc:
        print(f"item log disabled: {exc}", file=sys.stderr, flush=True)
        return lambda _event: None
    print(f"item log: {path.resolve()}", flush=True)
    lock = threading.Lock()
    written = [0]
    quiet = {3, 6, 7, 8, 11, 12, 39, 40, 46, 47, 58, 59, 60, 61, 91, 123}

    def log(event: dict[str, Any]) -> None:
        if written[0] >= 2000:
            return
        parameters = event.get("parameters")
        if not isinstance(parameters, dict):
            return
        routed = event.get("code")
        simple: dict[str, Any] = {}
        for key, value in parameters.items():
            try:
                number = int(key)
            except (TypeError, ValueError):
                continue
            if number == 252:
                if isinstance(value, int) and not isinstance(value, bool):
                    routed = value
                continue
            if isinstance(value, bool) or isinstance(value, (int, float)):
                simple[str(number)] = value
            elif isinstance(value, str):
                simple[str(number)] = value[:40]
            elif isinstance(value, (bytes, bytearray)):
                simple[str(number)] = f"bytes:{len(value)}"
        if not isinstance(routed, int) or routed in quiet:
            return
        line = json.dumps(
            {"t": int(time.time() * 1000), "code": routed, "params": simple}, sort_keys=True
        )
        with lock:
            if written[0] >= 2000:
                return
            written[0] += 1
            handle.write(line + "\n")

    return log


def format_snapshot_human(snapshot: dict[str, Any]) -> str:
    """Format a :meth:`MobileRadarState.snapshot` dict as readable console text."""
    zone = snapshot.get("zone") or {}
    zone_label = zone.get("name") or zone.get("mapId") or "unknown"
    local_player = snapshot.get("localPlayer") or {}
    lx = float(local_player.get("x", 0.0))
    ly = float(local_player.get("y", 0.0))
    hp = local_player.get("health")
    max_hp = local_player.get("maxHealth")
    hp_text = (
        f" hp={hp:.0f}/{max_hp:.0f}" if hp is not None and max_hp is not None
        else (f" hp={hp:.0f}" if hp is not None else "")
    )
    attack_text = " [UNDER ATTACK]" if local_player.get("underAttack") else ""
    players = snapshot.get("players") or []
    mobs = snapshot.get("mobs") or []
    resources = snapshot.get("resources") or []
    chests = snapshot.get("chests") or []
    objects = snapshot.get("objects") or []

    lines = [
        f"[rev {snapshot.get('revision', 0)}] zone={zone_label} you=({lx:.1f}, {ly:.1f}){hp_text}{attack_text} | "
        f"players={len(players)} mobs={len(mobs)} resources={len(resources)} chests={len(chests)} objects={len(objects)}"
    ]
    for title, items in (
        ("player", players),
        ("mob", mobs),
        ("resource", resources),
        ("chest", chests),
        ("object", objects),
    ):
        for item in items:
            lines.append(f"  {title}: {_format_marker(item)}")
    return "\n".join(lines)


def _format_marker(marker: dict[str, Any]) -> str:
    name = marker.get("label") or marker.get("type") or marker.get("kind") or f"#{marker.get('id')}"
    parts = [str(name)]
    if marker.get("guild"):
        parts.append(f"[{marker['guild']}]")
    if marker.get("tier") is not None:
        enchant = marker.get("enchantment")
        tier_text = f"T{marker['tier']}.{enchant}" if enchant else f"T{marker['tier']}"
        parts.append(tier_text)
    if marker.get("rarity") is not None:
        parts.append(f"rarity={marker['rarity']}")
    x = float(marker.get("x", 0.0))
    y = float(marker.get("y", 0.0))
    parts.append(f"@ ({x:.1f}, {y:.1f})")
    if marker.get("health") is not None:
        max_hp = marker.get("maxHealth")
        hp_text = f"hp={marker['health']:.0f}/{max_hp:.0f}" if max_hp is not None else f"hp={marker['health']:.0f}"
        parts.append(hp_text)
    if marker.get("itemPower") is not None:
        parts.append(f"ip={marker['itemPower']:.0f}")
    if marker.get("mounted"):
        parts.append("mounted")
    return " ".join(parts)


@dataclass
class _UdpSession:
    client_address: ClientAddress
    flow_id: str
    upstream_transport: asyncio.DatagramTransport
    upstream_source_port: int
    processor: RelayPhotonProcessor | None = None
    expiry_handle: asyncio.TimerHandle | None = None


class _UpstreamProtocol(asyncio.DatagramProtocol):
    def __init__(self, relay: UdpRelay, client_address: ClientAddress) -> None:
        self._relay = relay
        self._client_address = client_address
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: ClientAddress) -> None:
        self._relay._from_upstream(self._client_address, data)

    def error_received(self, exc: Exception) -> None:
        print(f"upstream UDP error for {self._client_address}: {exc}", file=sys.stderr)

    def connection_lost(self, exc: Exception | None) -> None:
        if exc is not None:
            print(f"upstream UDP connection lost for {self._client_address}: {exc}", file=sys.stderr)
        self._relay._upstream_lost(self._client_address)


class UdpRelay(asyncio.DatagramProtocol):
    """Forward UDP datagrams through one Photon processor per client."""

    def __init__(
        self,
        upstream_host: str | None,
        upstream_port: int,
        idle_timeout: float = 120.0,
        *,
        output_mode: OutputMode = "human",
        catalog_json: str | None = None,
        verbose: bool = False,
        on_snapshot: Callable[[dict[str, Any]], None] | None = None,
        resolve_upstream: Callable[[ClientAddress], tuple[str, int] | None] | None = None,
        on_session_closed: Callable[[ClientAddress], None] | None = None,
        event_hook: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._upstream_host = upstream_host
        self._upstream_port = upstream_port
        self._idle_timeout = idle_timeout
        self._output_mode: OutputMode = output_mode
        self._verbose = verbose
        self._on_snapshot = on_snapshot
        self._resolve_upstream = resolve_upstream
        self._on_session_closed = on_session_closed
        self._adapter = (
            AndroidPhotonAdapter(
                processor_factory=self._make_processor if verbose else RelayPhotonProcessor,
                catalog_json=catalog_json,
                event_hook=event_hook,
            )
            if output_mode in ("human", "snapshot")
            else None
        )
        self._listener: asyncio.DatagramTransport | None = None
        self._sessions: dict[ClientAddress, _UdpSession] = {}
        self._pending: dict[ClientAddress, list[bytes]] = {}
        self._upstream_source_ports: set[int] = set()
        self._upstream_source_ports_lock = threading.Lock()

    def _make_processor(
        self,
        *,
        on_event: Any,
        on_diagnostic: Any = None,
        strict_transport: bool = True,
        event_source: str = "local_relay",
    ) -> RelayPhotonProcessor:
        def wrapped_on_event(event: dict[str, Any]) -> None:
            print(
                f"[event] kind={event.get('kind')} code={event.get('code')} "
                f"routed={((event.get('metadata') or {}).get('routed_code'))} "
                f"shape={((event.get('metadata') or {}).get('shape'))}",
                flush=True,
            )
            on_event(event)

        def wrapped_on_diagnostic(diagnostic: dict[str, Any]) -> None:
            print(f"[diag] {json.dumps(diagnostic, separators=(',', ':'))}", flush=True)
            if on_diagnostic is not None:
                on_diagnostic(diagnostic)

        return RelayPhotonProcessor(
            on_event=wrapped_on_event,
            on_diagnostic=wrapped_on_diagnostic,
            strict_transport=strict_transport,
            event_source=event_source,
        )

    @property
    def upstream_source_ports(self) -> frozenset[int]:
        with self._upstream_source_ports_lock:
            return frozenset(self._upstream_source_ports)

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._listener = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: ClientAddress) -> None:
        address = addr
        if self._verbose:
            print(f"relay received {len(data)} bytes from {address}", flush=True)
        session = self._sessions.get(address)
        if session is not None:
            self._touch_session(session)
            self._send_to_upstream(session, data)
            return

        pending = self._pending.get(address)
        if pending is not None:
            if len(pending) < 64:
                pending.append(data)
            return

        self._pending[address] = [data]
        asyncio.get_running_loop().create_task(self._open_session(address))

    def error_received(self, exc: Exception) -> None:
        print(f"client UDP socket error: {exc}", file=sys.stderr)

    def connection_lost(self, exc: Exception | None) -> None:
        if exc is not None:
            print(f"client UDP socket closed: {exc}", file=sys.stderr)

    async def _open_session(self, address: ClientAddress) -> None:
        target = self._resolve_upstream(address) if self._resolve_upstream is not None else None
        if target is None:
            if self._upstream_host is None:
                self._pending.pop(address, None)
                print(f"no upstream target recorded for {address}", file=sys.stderr)
                return
            target = (self._upstream_host, self._upstream_port)
        protocol = _UpstreamProtocol(self, address)
        try:
            transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: protocol,
                remote_addr=target,
            )
        except (OSError, asyncio.CancelledError) as error:
            self._pending.pop(address, None)
            if isinstance(error, OSError):
                print(f"could not open upstream UDP flow for {address} -> {target}: {error}", file=sys.stderr)
            else:
                raise
            return

        if self._verbose:
            print(f"opened upstream UDP flow {address} -> {target[0]}:{target[1]}", flush=True)

        upstream_source_port = int(transport.get_extra_info("sockname")[1])
        with self._upstream_source_ports_lock:
            self._upstream_source_ports.add(upstream_source_port)

        flow_id = _flow_id_for_address(address)
        processor: RelayPhotonProcessor | None = None
        if self._adapter is not None:
            self._adapter.open_flow(flow_id)
        else:
            processor = RelayPhotonProcessor(
                on_event=lambda event: print(json.dumps(event, separators=(",", ":")), flush=True),
                on_diagnostic=(
                    (lambda diag: print(f"[diag] {json.dumps(diag, separators=(',', ':'))}", flush=True))
                    if self._verbose
                    else None
                ),
                strict_transport=True,
                event_source="local_relay",
            )

        session = _UdpSession(
            client_address=address,
            flow_id=flow_id,
            upstream_transport=transport,  # type: ignore[arg-type]
            upstream_source_port=upstream_source_port,
            processor=processor,
        )
        self._sessions[address] = session
        self._touch_session(session)
        for payload in self._pending.pop(address, []):
            self._send_to_upstream(session, payload)

    def _process_payload(self, session: _UdpSession, *, direction: str, payload: bytes) -> list[bytes]:
        if self._adapter is not None:
            result = self._adapter.process(session.flow_id, direction, payload)
            snapshot_json = result["snapshot"]
            if isinstance(snapshot_json, str):
                self._emit_snapshot(snapshot_json)
            return result["payloads"]  # type: ignore[return-value]
        assert session.processor is not None
        return session.processor.process_packets(direction=direction, payload=payload)

    def _emit_snapshot(self, snapshot_json: str) -> None:
        if self._on_snapshot is not None:
            snapshot = json.loads(snapshot_json)
            self._on_snapshot(snapshot)
            if self._output_mode == "snapshot":
                print(snapshot_json, flush=True)
            elif self._verbose:
                print(format_snapshot_human(snapshot), flush=True)
            return
        if self._output_mode == "snapshot":
            print(snapshot_json, flush=True)
            return
        snapshot = json.loads(snapshot_json)
        print(format_snapshot_human(snapshot), flush=True)

    def _send_to_upstream(self, session: _UdpSession, payload: bytes) -> None:
        try:
            outputs = self._process_payload(session, direction="client_to_upstream", payload=payload)
            if self._verbose:
                print(f"relay forwarding {len(outputs)} packet(s) upstream for {session.client_address}", flush=True)
            for output in outputs:
                session.upstream_transport.sendto(output)
        except Exception as error:
            print(f"stopping unsafe UDP flow for {session.client_address}: {error}", file=sys.stderr)
            self._close_session(session.client_address)

    def _from_upstream(self, address: ClientAddress, payload: bytes) -> None:
        session = self._sessions.get(address)
        if session is None:
            return
        self._touch_session(session)
        if self._verbose:
            print(f"relay received {len(payload)} bytes from upstream for {address}", flush=True)
        try:
            outputs = self._process_payload(session, direction="upstream_to_client", payload=payload)
            if self._verbose:
                print(f"relay forwarding {len(outputs)} packet(s) to {address}", flush=True)
            if self._listener is not None:
                for output in outputs:
                    self._listener.sendto(output, address)
        except Exception as error:
            print(f"stopping unsafe UDP flow for {address}: {error}", file=sys.stderr)
            self._close_session(address)

    def _touch_session(self, session: _UdpSession) -> None:
        if session.expiry_handle is not None:
            session.expiry_handle.cancel()
        session.expiry_handle = asyncio.get_running_loop().call_later(
            self._idle_timeout,
            self._close_session,
            session.client_address,
        )

    def _upstream_lost(self, address: ClientAddress) -> None:
        self._close_session(address, close_upstream=False)

    def _close_session(self, address: ClientAddress, *, close_upstream: bool = True) -> None:
        session = self._sessions.pop(address, None)
        if session is None:
            return
        if session.expiry_handle is not None:
            session.expiry_handle.cancel()
        with self._upstream_source_ports_lock:
            self._upstream_source_ports.discard(session.upstream_source_port)
        if self._adapter is not None:
            self._adapter.close_flow(session.flow_id)
        elif session.processor is not None:
            session.processor.finalize()
        if close_upstream:
            session.upstream_transport.close()
        if self._on_session_closed is not None:
            self._on_session_closed(address)

    def close(self) -> None:
        if self._listener is not None:
            self._listener.close()
            self._listener = None
        for address in tuple(self._sessions):
            self._close_session(address)
        self._pending.clear()


def _flow_id_for_address(address: ClientAddress) -> str:
    flow_id = ":".join(str(part) for part in address)
    return flow_id[:128] or "client"


async def serve_udp_relay(
    *,
    upstream_host: str | None = None,
    upstream_port: int = 5056,
    listen_host: str = "0.0.0.0",
    listen_port: int = 5056,
    idle_timeout: float = 120.0,
    transparent: bool = False,
    output_mode: OutputMode = "human",
    catalog_json: str | None = None,
    verbose: bool = False,
    on_snapshot: Callable[[dict[str, Any]], None] | None = None,
    stop_event: asyncio.Event | None = None,
    on_loop_ready: Callable[[asyncio.AbstractEventLoop, asyncio.Event], None] | None = None,
    event_hook: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    normalized_upstream = None if upstream_host in (None, "", "auto") else upstream_host
    redirector = None
    relay = UdpRelay(
        normalized_upstream,
        upstream_port,
        idle_timeout,
        output_mode=output_mode,
        catalog_json=catalog_json,
        verbose=verbose,
        on_snapshot=on_snapshot,
        event_hook=event_hook,
    )
    if transparent:
        from ass_radar.relay.windows_redirect import WindowsUdpRedirector

        redirector = WindowsUdpRedirector(normalized_upstream, upstream_port, listen_port, relay, verbose=verbose)
        relay._resolve_upstream = redirector.lookup_upstream
        relay._on_session_closed = redirector.forget_client
        upstream_display = redirector.upstream_address or f"auto:{upstream_port}"
    else:
        if normalized_upstream is None:
            raise ValueError("--upstream-host is required unless --transparent is enabled")
        upstream_display = f"{normalized_upstream}:{upstream_port}"
    loop = asyncio.get_running_loop()
    local_stop_event = stop_event if stop_event is not None else asyncio.Event()
    if on_loop_ready is not None:
        on_loop_ready(loop, local_stop_event)
    transport, _ = await loop.create_datagram_endpoint(
        lambda: relay,
        local_addr=(listen_host, listen_port),
    )
    redirect_task: asyncio.Task[None] | None = None
    stop_task: asyncio.Task[bool] | None = None
    try:
        if redirector is not None:
            redirect_task = await redirector.start()
        print(
            f"UDP relay listening on {listen_host}:{listen_port}, forwarding to {upstream_display}"
            + (" with transparent Windows redirection" if redirector is not None else "")
            + f" (output={output_mode})",
            flush=True,
        )
        stop_task = asyncio.create_task(local_stop_event.wait())
        if redirect_task is None:
            await stop_task
        else:
            done, pending = await asyncio.wait(
                {redirect_task, stop_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            if redirect_task in done:
                await redirect_task
    finally:
        if stop_task is not None and not stop_task.done():
            stop_task.cancel()
            try:
                await stop_task
            except asyncio.CancelledError:
                pass
        if redirect_task is not None and not redirect_task.done():
            redirect_task.cancel()
            try:
                await redirect_task
            except asyncio.CancelledError:
                pass
        relay.close()
        transport.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Relay live UDP traffic through the Photon processor.")
    parser.add_argument(
        "--upstream-host",
        default=None,
        help="Destination game server hostname/IP, or omit/'auto' with --transparent to follow zone changes",
    )
    parser.add_argument("--upstream-port", type=int, default=5056)
    parser.add_argument("--listen-host", default="0.0.0.0")
    parser.add_argument("--listen-port", type=int, default=5056)
    parser.add_argument("--idle-timeout", type=float, default=120.0)
    parser.add_argument(
        "--transparent",
        action="store_true",
        help="intercept local Windows UDP traffic to the upstream server (requires Administrator)",
    )
    parser.add_argument(
        "--output",
        choices=("human", "snapshot", "raw"),
        default="human",
        help="output format: human-readable radar state, JSON snapshots, or raw Photon events",
    )
    parser.add_argument(
        "--catalog",
        type=pathlib.Path,
        default=None,
        help="optional path to a phone_radar_catalog_v2 JSON file for zone/mob/item names",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="print per-packet relay and WinDivert debug logs",
    )
    parser.add_argument(
        "--item-log",
        type=pathlib.Path,
        nargs="?",
        const=pathlib.Path("item_events.log"),
        default=None,
        help="write the raw item events to a log file (default: item_events.log)",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="open a live Tkinter radar window",
    )
    parser.add_argument(
        "--mask",
        type=pathlib.Path,
        default=None,
        help="optional occupancy mask image or directory of {zone_id}.png masks for A* pathfinding",
    )
    parser.add_argument(
        "--game-path",
        type=pathlib.Path,
        default=None,
        help="optional path to the game program or its folder, used by the GUI Start game button",
    )
    args = parser.parse_args()
    if not args.transparent and args.upstream_host in (None, "", "auto"):
        parser.error("--upstream-host is required unless --transparent is set")
    if not 1 <= args.upstream_port <= 65535 or not 1 <= args.listen_port <= 65535:
        parser.error("UDP ports must be between 1 and 65535")
    if args.idle_timeout <= 0:
        parser.error("idle timeout must be positive")
    if args.gui and args.output == "raw":
        parser.error("--gui requires --output human or snapshot")
    catalog_json = args.catalog.read_text(encoding="utf-8") if args.catalog is not None else None
    event_hook = item_event_logger(args.item_log) if args.item_log is not None else None
    if args.gui:
        _run_with_gui(args, catalog_json=catalog_json, event_hook=event_hook)
        return
    try:
        asyncio.run(
            serve_udp_relay(
                upstream_host=args.upstream_host,
                upstream_port=args.upstream_port,
                listen_host=args.listen_host,
                listen_port=args.listen_port,
                idle_timeout=args.idle_timeout,
                transparent=args.transparent,
                output_mode=args.output,
                catalog_json=catalog_json,
                verbose=args.verbose,
                event_hook=event_hook,
            )
        )
    except KeyboardInterrupt:
        pass


def _run_with_gui(
    args: argparse.Namespace,
    *,
    catalog_json: str | None,
    event_hook: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    from ass_radar.relay.gui import RadarGui
    from ass_radar.relay.market_feed import MARKET_FEED

    MARKET_FEED.load()
    host_label = args.upstream_host or "auto"
    title = f"ass_radar — {host_label}:{args.upstream_port}"
    gui = RadarGui(
        title=title,
        mask_path=args.mask,
        game_path=args.game_path,
    )
    loop_holder: dict[str, Any] = {}
    loop_ready = threading.Event()

    def on_loop_ready(loop: asyncio.AbstractEventLoop, stop_event: asyncio.Event) -> None:
        loop_holder["loop"] = loop
        loop_holder["stop_event"] = stop_event
        loop_ready.set()
        gui.set_status("Relay active")

    def run_relay() -> None:
        try:
            asyncio.run(
                serve_udp_relay(
                    upstream_host=args.upstream_host,
                    upstream_port=args.upstream_port,
                    listen_host=args.listen_host,
                    listen_port=args.listen_port,
                    idle_timeout=args.idle_timeout,
                    transparent=args.transparent,
                    output_mode=args.output,
                    catalog_json=catalog_json,
                    verbose=args.verbose,
                    on_snapshot=gui.update_snapshot,
                    on_loop_ready=on_loop_ready,
                    event_hook=event_hook,
                )
            )
        except Exception as exc:
            gui.set_status(f"Relay error: {exc}")
            print(f"relay error: {exc}", file=sys.stderr, flush=True)
        finally:
            loop_ready.set()

    def stop_relay() -> None:
        loop_ready.wait(timeout=1.0)
        loop = loop_holder.get("loop")
        stop_event = loop_holder.get("stop_event")
        if loop is not None and stop_event is not None and not loop.is_closed():
            loop.call_soon_threadsafe(stop_event.set)

    thread = threading.Thread(target=run_relay, daemon=True)
    thread.start()
    try:
        gui.run(on_close=stop_relay)
    except KeyboardInterrupt:
        stop_relay()
        gui.close()
    finally:
        stop_relay()
        thread.join(timeout=2.0)


if __name__ == "__main__":
    main()

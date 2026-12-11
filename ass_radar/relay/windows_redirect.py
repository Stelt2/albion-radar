from __future__ import annotations

import asyncio
import ctypes
import ipaddress
import socket
import sys
import threading
from collections.abc import Collection, MutableMapping
from typing import Any, Literal

PacketAction = Literal["client_redirected", "reply_rewritten", "upstream_passthrough", "unchanged"]
ClientEndpoint = tuple[str, int]
UpstreamEndpoint = tuple[str, int]


def rewrite_local_udp_packet(
    packet: Any,
    *,
    upstream_address: str | None,
    upstream_port: int,
    listen_port: int,
    upstream_source_ports: Collection[int],
    flow_targets: MutableMapping[ClientEndpoint, UpstreamEndpoint] | None = None,
) -> PacketAction:
    """Rewrite one local IPv4 UDP packet for the explicit relay socket."""
    if getattr(packet, "ipv4", None) is None or getattr(packet, "udp", None) is None:
        return "unchanged"

    if packet.dst_port == upstream_port and (
        upstream_address is None or packet.dst_addr == upstream_address
    ):
        if packet.src_port in upstream_source_ports:
            return "upstream_passthrough"
        if packet.src_addr is None or packet.dst_addr is None:
            return "unchanged"
        if packet.dst_addr == packet.src_addr or _is_non_routable_target(packet.dst_addr):
            return "unchanged"
        if flow_targets is not None:
            flow_targets[(str(packet.src_addr), int(packet.src_port))] = (
                str(packet.dst_addr),
                int(packet.dst_port),
            )
        packet.dst_addr = packet.src_addr
        packet.dst_port = listen_port
        return "client_redirected"

    if (
        packet.src_port == listen_port
        and packet.src_addr is not None
        and packet.src_addr == packet.dst_addr
    ):
        target_address = upstream_address
        target_port = upstream_port
        if flow_targets is not None:
            mapped = flow_targets.get((str(packet.dst_addr), int(packet.dst_port)))
            if mapped is not None:
                target_address, target_port = mapped
        if target_address is None:
            return "unchanged"
        packet.src_addr = target_address
        packet.src_port = target_port
        return "reply_rewritten"

    return "unchanged"


def _is_non_routable_target(address: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return True
    return ip.is_loopback or ip.is_multicast or ip.is_unspecified


class WindowsUdpRedirector:
    def __init__(
        self,
        upstream_host: str | None,
        upstream_port: int,
        listen_port: int,
        relay: Any,
        *,
        verbose: bool = False,
    ) -> None:
        self.upstream_address: str | None = (
            str(ipaddress.IPv4Address(socket.gethostbyname(upstream_host)))
            if upstream_host is not None
            else None
        )
        self.upstream_port = upstream_port
        self.listen_port = listen_port
        self._relay = relay
        self._verbose = verbose
        self._ready: asyncio.Future[None] | None = None
        self._flow_targets: dict[ClientEndpoint, UpstreamEndpoint] = {}
        self._flow_targets_lock = threading.Lock()

    def lookup_upstream(self, client_address: tuple[Any, ...]) -> UpstreamEndpoint | None:
        if len(client_address) < 2:
            return None
        key = (str(client_address[0]), int(client_address[1]))
        with self._flow_targets_lock:
            return self._flow_targets.get(key)

    def forget_client(self, client_address: tuple[Any, ...]) -> None:
        if len(client_address) < 2:
            return
        key = (str(client_address[0]), int(client_address[1]))
        with self._flow_targets_lock:
            self._flow_targets.pop(key, None)

    @property
    def filter(self) -> str:
        if self.upstream_address is not None:
            dst_clause = f"(ip.DstAddr == {self.upstream_address} and udp.DstPort == {self.upstream_port})"
        else:
            dst_clause = f"udp.DstPort == {self.upstream_port}"
        return f"outbound and !impostor and udp and ({dst_clause} or udp.SrcPort == {self.listen_port})"

    async def start(self) -> asyncio.Task[None]:
        if sys.platform != "win32":
            raise OSError("transparent UDP redirection is only available on Windows")
        if not ctypes.windll.shell32.IsUserAnAdmin():
            raise PermissionError("transparent UDP redirection requires an Administrator terminal")

        loop = asyncio.get_running_loop()
        self._ready = loop.create_future()
        task = loop.create_task(self._run())
        try:
            await self._ready
        except BaseException:
            await task
            raise
        return task

    async def _run(self) -> None:
        try:
            import pydivert
        except ImportError as error:
            setup_error = RuntimeError(
                'install transparent-mode support with: python -m pip install -e ".[transparent-windows]"'
            )
            if self._ready is not None and not self._ready.done():
                self._ready.set_exception(setup_error)
            raise setup_error from error

        try:
            async with pydivert.Divert(self.filter) as diverter:
                print(f"WinDivert active; filter: {self.filter}", flush=True)
                if self._ready is not None and not self._ready.done():
                    self._ready.set_result(None)
                async for packet in diverter:
                    with self._flow_targets_lock:
                        action = rewrite_local_udp_packet(
                            packet,
                            upstream_address=self.upstream_address,
                            upstream_port=self.upstream_port,
                            listen_port=self.listen_port,
                            upstream_source_ports=self._relay.upstream_source_ports,
                            flow_targets=self._flow_targets,
                        )
                    await diverter.send_async(packet)
                    if self._verbose:
                        print(
                            f"WinDivert {action}: {packet.src_addr}:{packet.src_port} "
                            f"-> {packet.dst_addr}:{packet.dst_port} ({len(packet.raw)} bytes)",
                            flush=True,
                        )
        except BaseException as error:
            if self._ready is not None and not self._ready.done():
                self._ready.set_exception(error)
            raise

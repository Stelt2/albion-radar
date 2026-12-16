# Architecture

The project is a pipeline. Each stage has one job, a small public surface and
its own safety limits. This page shows the stages, the data that moves between
them, the threads, and the trust boundaries.

## Stage map

```
                       +-------------------------------+
 game client  --UDP-->  |  UDP relay (asyncio)          |
                       |  ass_radar.relay.udp_proxy    |
                       +---------------+---------------+
                                       |
                    per client, one SplitDhSession
                                       |
                       +---------------v---------------+
                       |  Photon crypto transport      |
                       |  RelayPhotonCryptoTransport   |
                       |  - rewrite DH public value    |
                       |  - decrypt / re-encrypt       |
                       +---------------+---------------+
                                       | decrypted payloads
                       +---------------v---------------+
                       |  Radar extractor              |
                       |  RelayRadarExtractor          |
                       |  - PhotonParser per direction |
                       |  - DecryptedRadarEventBridge  |
                       +---------------+---------------+
                                       | radar event dicts
                       +---------------v---------------+
                       |  Mobile state                 |
                       |  AndroidPhotonAdapter         |
                       |  MobileDomainRouter           |
                       |  MobileRadarState             |
                       +---------------+---------------+
                                       | marker_snapshot_v1 JSON
                       +---------------v---------------+
                       |  Consumers                    |
                       |  - Tkinter radar window       |
                       |  - Android app                |
                       |  - console writer             |
                       `-------------------------------'
```

The GUI also runs the loop in reverse: it reads the snapshot, chooses a target,
computes a path, and sends stick directions to a virtual gamepad. That closes
the loop from packet to character movement.

## Layers and their rules

### Layer 1: transport and crypto

Files: `ass_radar.photon.packet`, `dh`, `split_dh`, `encrypted`, `rewrite`.

- The proxy must keep the client and server sessions alive while it sits in the
  middle. It cannot simply forward encrypted bytes, because it needs the
  plaintext.
- `SplitDhSession` presents its own Diffie-Hellman public value to each side and
  keeps one AES key per side. Each side believes it talks to the other side.
- Rewriting is only safe while the whole stream is intact. A lost fragment, a
  gap, or a new key means the relay cannot decode later packets. The transport
  reports that state and, in strict mode, raises
  `RelayPhotonTransportDesync` so the flow stops instead of forwarding
  unreadable data.

### Layer 2: framing and decode

Files: `ass_radar.photon.packet`, `ass_radar.photon.deserializer`,
`ass_radar.photon.events`.

- One UDP datagram can hold several Photon commands. A large message can span
  several datagrams as fragments.
- The parser is bounded: it caps message size, value count, depth, fragment
  count, pending segments and pending bytes. Truncated or hostile input becomes
  a parse error with a code, not an exception that kills the relay.
- The deserializer has two APIs. The permissive API fills missing values with
  defaults. The strict API raises `PhotonDecodeError` with a stable code.

### Layer 3: event extraction

File: `ass_radar.relay.processor`, `ass_radar.relay.event_bridge`.

- Plain events pass through `post_process_event`, which copies the routed code
  into parameter `252` and, for move events, unpacks `x` and `y` from parameter
  `1`.
- `DecryptedRadarEventBridge` learns an 8-byte XOR code from key-sync events
  (codes 600 and 602). It uses that code to decode the spawn position on event
  29 and the move position on event 3.
- Every emitted event is a plain `dict` with a fixed shape:
  `type`, `kind`, `code`, `parameters`, `source`, `metadata`. The metadata
  carries `position_source`, `routed_code`, `shape`, `direction`, and
  `outer_message_type`.

### Layer 4: state

File: `ass_radar.mobile_core`.

- `MobileDomainRouter` maps routed codes to small handlers. Each handler writes
  into `MobileRadarState` and returns whether anything changed.
- `revision` counts accepted changes. Consumers use it to skip unchanged work.
- The state does not keep packet internals, raw bytes or keys. `snapshot()`
  returns a JSON-safe document only.
- Every value is bounded. Identifiers are capped at 2^53-1, text at 128
  characters, coordinates at 100000 in absolute value, and each bucket at 512
  entities.

### Layer 5: consumers

Files: `ass_radar.relay.gui`, `mobile_core.AndroidPhotonAdapter`, `udp_proxy`.

- The GUI polls a snapshot every 33 ms. It never touches the relay thread
  directly; `update_snapshot` and `set_status` take a lock.
- The Android adapter returns `payloads` and an optional snapshot string from
  one call. It emits a snapshot only when the revision advanced.
- The console writer prints a readable summary or one JSON line.

## Data contract between layers

| Producer | Consumer | Data |
| --- | --- | --- |
| `UdpRelay` | `AndroidPhotonAdapter` | `(flow_id, direction, payload)` |
| `AndroidPhotonAdapter` | `UdpRelay` | `{"payloads": [...], "snapshot": str or None}` |
| Photon parser | bridge | `EventData`, `OperationRequest`, `OperationResponse` |
| Bridge and extractor | router | raw event dict with `kind`, `code`, `parameters`, `metadata` |
| `MobileDomainRouter` | `AndroidPhotonAdapter` | `MobileRadarState`, `revision` |
| `MobileRadarState` | GUI, phone, console | `marker_snapshot_v1` dict |
| `RadarGui` | `VirtualXboxGamepad` | directions, speed, button names |
| `UdpRelay` | `WindowsUdpRedirector` | `(client_ip, client_port)` to upstream address map |

## Threads

| Thread | Owner | Work |
| --- | --- | --- |
| Main thread | Tkinter | Window, `_poll` every 33 ms, drawing, input |
| Relay thread | `udp_proxy._run_with_gui` | `asyncio.run(serve_udp_relay(...))`, all UDP and crypto |
| asyncio loop | relay thread | Datagram endpoints, redirector task |
| Callers | Any | `RadarEventBus.publish`, `MobileDomainRouter.dispatch` |

Rules that keep this safe:

- `RadarGui` stores snapshots under a lock and reads them under the same lock.
- `RadarEventBus` copies the subscriber list under an `RLock` before it calls
  any callback, so a callback can unsubscribe itself.
- `RelayPhotonProcessor` and its parts use a condition, an operation lock and a
  callback queue. A callback never runs inside a transport operation.
- The GUI never calls the gamepad from the relay thread.

## Trust boundaries

1. **Network to relay.** All input is untrusted. Limits are in
   [photon.md](photon.md) and [mobile-core.md](mobile-core.md).
2. **Relay to state.** `player_positions` gates positions:
   - Only `local_relay_xor`, `local_relay_decrypted`, `vps_relay_xor` and
     `vps_relay_decrypted` count as trusted live positions.
   - Only `vps_relay_xor` and `local_relay_xor` count as trusted spawn
     positions.
   - A position must be finite and at most 100000 in absolute value.
3. **Relay to logs.** `normalize_relay_radar_event` removes every metadata key
   whose name contains `token`, `key` or `xor`, except `position_source`. The
   diagnostics filters use allow lists, and they report key lengths and hashes,
   never key bytes.
4. **Snapshot to UI.** The snapshot has a schema tag, sorts markers by id and
   carries no raw packets or keys.

## State machine of the relay flow

```
new client datagram
   -> session buffer (max 64 datagrams) while the upstream endpoint opens
   -> session active: process, forward, touch idle timer
   -> idle 120 s, upstream closed, or unsafe flow
   -> close session: close flow, finalize crypto, forget client
```

`RelayPhotonProcessor.finalize()` is idempotent. After finalization, callbacks
are dropped and one `processor_finalized` diagnostic is queued.

## Auto-move loop

```
snapshot (33 ms)
  -> zone sync and camera
  -> combat pause check
  -> mount return check
  -> route update: target, A*, waypoints, directions
  -> casting
  -> gamepad stick and buttons
  -> draw
```

The phases are `travel`, `gathering` and `post_gather`. [gui.md](gui.md) gives
the transition rules and every limit.

## Why the project is split this way

- The state model has no Tkinter and no Windows code, so it runs on any system
  and can feed a phone app.
- The relay has no drawing code, so it can run headless.
- The GUI has no packet code, so it can be tested with plain dictionaries.
- The tests build `RadarGui` with `__new__`, which skips Tk and the gamepad.

## Related reading

- [events.md](events.md): the event model and route tables.
- [photon.md](photon.md): the protocol details.
- [relay.md](relay.md): the CLI and session lifecycle.
- [mobile-core.md](mobile-core.md): the snapshot contract.

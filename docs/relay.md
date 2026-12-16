# Relay

The relay sits between the game client and the game server. It decodes both
directions, writes a radar state, and forwards the original traffic.

Main module: `ass_radar/relay/udp_proxy.py`.

## Start the relay

```bash
python -m ass_radar.relay.udp_proxy --upstream-host <host>
```

The flow in short:

```
client -> relay :5056 -> crypto -> extractor -> state -> consumer
client <- relay :5056 <- crypto <- server
```

## Command line options

| Option | Type | Default | Meaning |
| --- | --- | --- | --- |
| `--upstream-host` | text | `None` | Game server host or IP. Omit, or use `auto`, with `--transparent` to follow the client |
| `--upstream-port` | int | `5056` | Server UDP port |
| `--listen-host` | text | `0.0.0.0` | Local address to bind |
| `--listen-port` | int | `5056` | Local UDP port |
| `--idle-timeout` | float | `120.0` | Seconds before a quiet client session closes |
| `--transparent` | flag | off | Intercept local UDP with WinDivert (Windows, Administrator) |
| `--output` | `human`, `snapshot`, `raw` | `human` | Console output mode |
| `--catalog` | path | `None` | `phone_radar_catalog_v2` JSON with zone, mob and item names |
| `--verbose` | flag | off | Per-packet relay and WinDivert logs |
| `--item-log` | path, optional | `None` | Write raw item events; the bare flag writes `item_events.log` |
| `--gui` | flag | off | Open the Tkinter radar window |
| `--mask` | path | `None` | One mask image or a folder of `{zone_id}.png` masks for A* |
| `--game-path` | path | `None` | Game program or its folder, for the **Start game** button |

Validation before start:

| Rule | Error |
| --- | --- |
| No upstream host and not transparent | `--upstream-host is required unless --transparent is set` |
| A port outside 1..65535 | `UDP ports must be between 1 and 65535` |
| A timeout of 0 or less | `idle timeout must be positive` |
| `--gui` with `--output raw` | `--gui requires --output human or snapshot` |

The catalog file is read once, as UTF-8 text. A bad catalog raises
`ValueError("invalid mobile catalog ...")` before the window opens.

## Output modes

| Mode | What it prints | Used by |
| --- | --- | --- |
| `human` | One readable block per revision | Console checks |
| `snapshot` | One compact JSON line per revision | Loggers, phone bridges |
| `raw` | One JSON event per line | Debugging and captures |

`human` output starts with a summary line and then one line per marker:

```
[rev 118] zone=Lymhurst you=(12.0, -30.5) hp=1180/1200 [UNDER ATTACK] | players=2 mobs=1 resources=6 chests=1 objects=0
  player: Name [Guild] @ (14.2, -28.0) hp=900/1200 ip=1300 mounted
  mob: mob:42 @ (20.0, -35.0) hp=310
  resource: log T5.2 @ (18.0, -40.0)
  chest: blue r2 @ (-4.0, 8.0)
  object: fishing:FOO @ (1.0, 2.0)
```

Marker text rules:

- The name is `label`, then `type`, then `kind`, then `#id`.
- A tier prints as `T5` or `T5.2` when an enchantment exists.
- A rarity prints as `rarity=N`.
- Health prints as `hp=900/1200` when a maximum is known, else `hp=900`.
- Item power prints as `ip=1300`, and `mounted` appears last.

`--output raw` prints the dictionaries from the extractor, not snapshots.
Each one has this shape:

```json
{"type": "radar_event", "kind": "event", "code": 3,
 "parameters": {"0": 77, "4": 12.5, "5": -8.0, "252": 3},
 "source": "local_relay",
 "metadata": {"decrypted": true, "direction": "upstream_to_client",
              "outer_message_type": 132, "position_source": "local_relay_xor",
              "routed_code": 3, "shape": "inner_event"}}
```

## Transparent mode on Windows

Add `--transparent`. The relay loads `WindowsUdpRedirector`
(`ass_radar/relay/windows_redirect.py`).

Requirements:

- Windows.
- An Administrator terminal, checked with `IsUserAnAdmin`.
- `pydivert`, from the `transparent-windows` extra.

The WinDivert filter:

| Case | Filter |
| --- | --- |
| Fixed upstream address | `outbound and !impostor and udp and ((ip.DstAddr == A and udp.DstPort == 5056) or udp.SrcPort == 5056)` |
| Upstream learned per client | `outbound and !impostor and udp and (udp.DstPort == 5056 or udp.SrcPort == 5056)` |

Packet rewriting, one datagram at a time:

| Case | Action | Change |
| --- | --- | --- |
| Outbound to the server port | `client_redirected` | Destination becomes the local listen address and port; the real target is stored per client |
| Reply from the listen port to itself | `reply_rewritten` | Source becomes the stored upstream address and port |
| A packet from a relay upstream socket | `upstream_passthrough` | None |
| Loopback, multicast or unspecified target | `unchanged` | None |
| Any other packet | `unchanged` | None |

`rewrite_local_udp_packet(...)` is a pure function, so you can test the rewrite
without WinDivert. It returns the action string.

Stop with Ctrl+C. This releases the filter.

## Session model

`UdpRelay` is an `asyncio.DatagramProtocol`. It keeps one session per client
address.

| Step | Detail |
| --- | --- |
| First datagram | Stored in a pending list (max 64) while the upstream endpoint opens |
| Upstream opens | A UDP socket is created to the target; its source port is recorded |
| Flow opens | `AndroidPhotonAdapter.open_flow(flow_id)` or a new `RelayPhotonProcessor` |
| Pending flush | Buffered datagrams go upstream in order |
| Touch | Each datagram restarts the idle timer |
| Close | On idle timeout, upstream close, or a processing error: close the flow, finalize crypto, forget the client |

`flow_id` is the client address joined with `:` and cut to 128 characters, for
example `127.0.0.1:52111`.

A processing error prints `stopping unsafe UDP flow for <addr>: <error>` and
closes the session. The relay does not forward a packet it could not translate.

## Per-client pipeline

The adapter builds one `RelayPhotonProcessor` per flow:

```
RelayPhotonProcessor
  RelayPhotonCryptoTransport
    SplitDhSession          rewrite DH, decrypt, re-encrypt, keep fragments
  RelayRadarExtractor
    PhotonParser per direction
    DecryptedRadarEventBridge  learn XOR code, decode positions
```

| Option | Default | Meaning |
| --- | --- | --- |
| `strict_transport` | `True` in the relay | Raise `RelayPhotonTransportDesync` when the stream is lost or a key is missing after a rewrite |
| `event_source` | `local_relay` | Prefix for `metadata.position_source` |

`process_packets(direction=..., payload=...)` returns a list of payloads to
forward. A direction other than `client_to_upstream` or `upstream_to_client`
returns `[]` with an `invalid_direction` diagnostic.

`finalize()` is safe to call twice. It waits for active callbacks, closes the
crypto transport, finalizes every parser, and returns `False` when any stream
was incomplete.

### What the extractor adds

- ML: every event gets parameter `252`; requests and responses get `253`.
- Move events gain `parameters[4]` and `[5]` when the payload holds them.
- Event 3 and event 29 gain XOR-decoded positions when the key is known.
- Unresolvable routes are dropped, not guessed.
- Diagnostic-only routes (600, 602) update state and emit no marker.

### Event metadata keys

| Key | Type | Meaning |
| --- | --- | --- |
| `decrypted` | bool | The payload was ciphertext |
| `direction` | str | `client_to_upstream` or `upstream_to_client` |
| `outer_message_type` | int | 2, 3, 4, 7, 130, 131 or 132 |
| `position_source` | str | `local_relay_xor`, `local_relay_decrypted`, `local_relay_plain`, or the injected prefix plus suffix |
| `routed_code` | int | The canonical code |
| `shape` | str | `plain_event`, `inner_event`, `direct_event`, and the matching request and response names |
| `return_code` | int | Responses only |
| `spawn_position` | `{x, y}` | New-character events with a decoded position |

### Redaction

`normalize_relay_radar_event(event, event_source="vps_relay")`:

1. Copies the event.
2. Sets `source`.
3. Rewrites `metadata.position_source` from `relay_xor` or `relay_decrypted`
   to `<event_source>_xor` or `<event_source>_decrypted`.
4. Deletes every metadata key whose lower-case name holds `token`, `key` or
   `xor`, except `position_source`.

Diagnostics use allow lists: `_safe_split_dh_diagnostic`,
`_safe_decrypted_probe_candidates`, `_safe_bridge_diagnostic`. They keep
lengths, statuses, offsets and hashes. They never keep a key or a plaintext.

## Diagnostic types

| `eventType` | Source | Common `status` values |
| --- | --- | --- |
| `public_value_rewrite` | Split DH | `rewritten`, `missing_key` |
| `encrypted_translate` | Crypto | `translated`, `not_block_aligned`, `missing_keys`, `fragment_rejected` |
| `fragment_transport` | Split DH | `stream_lost` |
| `radar_extraction` | Extractor | `invalid_direction`, `incomplete_stream`, `processor_finalized`, `failed` |
| `radar_bridge` | Bridge | `key_sync_updated`, `move_decoded`, `spawn_position_decoded`, and the failure variants |

`RadarPhotonProcessor` swallows extractor exceptions and reports them as
`radar_extraction` with `status="failed"` and `reason=<exception class>`.
A transport desync is different: it is raised to the caller and stops the flow.

## Item log

`--item-log` writes one JSON line per item-related raw event, at most 2000.

```bash
python -m ass_radar.relay.udp_proxy --upstream-host HOST --item-log items.log
```

- The path defaults to `item_events.log` when the option has no value.
- Quiet codes are skipped: 3, 6, 7, 8, 11, 12, 39, 40, 46, 47, 58, 59, 60, 61,
  91, 123.
- Each line has `t` (ms), `code` and `params`.
- Values are kept as numbers, strings up to 40 characters, or `bytes:N`.
- Parameter `252` sets the routed code and is not written.
- If the file cannot open, the relay prints `item log disabled: <error>` and
  carries on.

## GUI hosting

`--gui` starts the relay in a daemon thread and runs Tkinter in the main thread.

- `on_snapshot=gui.update_snapshot` feeds the window.
- `on_loop_ready` stores the event loop and sets the status `Relay active`.
- Closing the window calls the stop callback, which sets the asyncio stop event
  through `call_soon_threadsafe`, so no loop call crosses threads unsafely.
- A relay error sets the status to `Relay error: <message>`.

## Tests and checks

- `tests/test_second_desktop.py` covers the setup check, not the relay.
- The relay path is checked by running it against a live game; there is no
  automated UDP test.
- `WindowsUdpRedirector` is not tested. The pure rewrite function is small and
  has no test file.

## Related reading

- [photon.md](photon.md): the crypto and framing below this layer.
- [mobile-core.md](mobile-core.md): the state the relay feeds.
- [configuration.md](configuration.md): all options in one table.
- [troubleshooting.md](troubleshooting.md): relay symptoms.

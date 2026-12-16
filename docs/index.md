# ass_radar documentation

`ass_radar` is a Python package and local tool for one job: read the network
traffic of an Albion-style game, decode its Photon messages, keep a small live
model of the map, and show or use that model. The same package also drives the
game with a virtual Xbox controller.

The project has five parts:

1. **Capture and decode.** A UDP relay reads game packets and decodes the
   Photon protocol, including the encrypted handshake and encrypted payloads.
2. **State.** A platform-neutral model keeps players, mobs, resources, chests,
   objects and inventory, and exports it as a JSON snapshot.
3. **Presentation.** A Tkinter radar window draws the map, the markers and an
   overview of gathered items. A second consumer can be a phone app that reads
   the same snapshots.
4. **Automation.** A pathfinder, a virtual gamepad, combat casting and mount
   recovery move the character to resources.
5. **Checks.** A command that verifies a second Windows desktop setup, plus
   tests for the main flows.

> **Scope.** This is a local tool for a game you run. It needs a relay, your
> own machine and your own game client. It does not connect to a server of this
> project.

## Documentation map

| Document | Read it for |
| --- | --- |
| [getting-started.md](getting-started.md) | Install, first run, the four run modes, a first checklist |
| [architecture.md](architecture.md) | Layers, data flow, threads, trust boundaries |
| [events.md](events.md) | `RadarEvent`, the event bus, path stats, product route sets |
| [photon.md](photon.md) | Packet framing, deserializer, encryption, DH handshake, XOR positions |
| [relay.md](relay.md) | CLI options, UDP sessions, transparent mode, processor pipeline |
| [mobile-core.md](mobile-core.md) | Marker state, snapshot JSON schema, catalog schema, Android adapter |
| [gui.md](gui.md) | Radar window, tabs, auto move, combat, alerts, start game, settings |
| [maps-and-pathfinding.md](maps-and-pathfinding.md) | `zones.json`, `Maps/`, map transform, A*, stick mapping |
| [configuration.md](configuration.md) | Every setting key, CLI option, file path and limit |
| [testing.md](testing.md) | How to run the tests and what each file proves |
| [troubleshooting.md](troubleshooting.md) | Symptom, cause and fix |
| [api.md](api.md) | Full API reference with signatures |
| [appendix.md](appendix.md) | Data files, the Gradio helper, versioning, licensing |
| [second_desktop.md](second_desktop.md) | Run the game and the radar on a second Windows desktop |

## What the package gives you

| Area | Module | Main entry points |
| --- | --- | --- |
| Event model | `ass_radar.events` | `RadarEvent`, `RadarEventBus`, `RuntimeSource`, `Subscription` |
| Event telemetry | `ass_radar.event_path_stats` | `EventPathStats`, `EventPathSnapshot` |
| Route classification | `ass_radar.product_events` | `resolve_event_route`, `EventRoute`, `PRODUCT_EVENT_SETS` |
| Position trust | `ass_radar.player_positions` | `is_trusted_player_position_source`, `is_plausible_player_position` |
| Protocol types | `ass_radar.photon.types` | `ByteArray`, `EventData`, `OperationRequest`, `OperationResponse` |
| Decoding | `ass_radar.photon.deserializer` | `deserialize_event`, `deserialize_*_strict`, `PhotonDecodeError` |
| Framing | `ass_radar.photon.packet` | `PhotonParser` |
| Encryption | `ass_radar.photon.encrypted` | `translate_encrypted_messages`, `find_encrypted_message_targets` |
| Handshake | `ass_radar.photon.dh`, `split_dh` | `derive_aes_key`, `SplitDhSession` |
| Handshake rewrite | `ass_radar.photon.rewrite` | `rewrite_public_value`, `find_public_value_target` |
| Relay | `ass_radar.relay.udp_proxy` | `main`, `UdpRelay`, `serve_udp_relay` |
| Relay pipeline | `ass_radar.relay.processor` | `RelayPhotonProcessor`, `RelayRadarExtractor` |
| XOR positions | `ass_radar.relay.event_bridge` | `DecryptedRadarEventBridge` |
| State and snapshot | `ass_radar.mobile_core` | `MobileRadarState`, `MobileDomainRouter`, `AndroidPhotonAdapter` |
| Window | `ass_radar.relay.gui` | `RadarGui` |
| Pathfinding | `ass_radar.relay.pathfinding` | `astar_path`, `compute_movement_step` |
| Map alignment | `ass_radar.relay.map_alignment` | `MapAlignmentManager`, `DrawImageMapTransform` |
| Gamepad | `ass_radar.relay.gamepad` | `VirtualXboxGamepad`, `directions_to_stick` |
| Combat | `ass_radar.relay.casting` | `CastSpec`, `CooldownTracker`, `DEFAULT_ROTATION` |
| Game launch | `ass_radar.relay.game_launcher` | `find_game_executable`, `launch_game` |
| Settings | `ass_radar.relay.settings` | `load_settings`, `save_settings` |
| Second desktop check | `ass_radar.relay.second_desktop` | `check_second_desktop`, `format_report`, `main` |

## Requirements

| Item | Value |
| --- | --- |
| Python | 3.10 or newer (`requires-python = ">=3.10"`) |
| Type checker target | Python 3.11 |
| Required package | `pycryptodome >= 3.19` |
| Optional, Windows | `pydivert >= 4.0,<5` (transparent mode) |
| Optional, Windows | `vgamepad >= 0.1.0` and the ViGEmBus driver (virtual gamepad) |
| Optional, GUI | `Pillow` (map images and the walkable grid) and Tkinter, which ships with Python |
| Package version | `0.3.3` |

`Pillow` is imported by `ass_radar.relay.pathfinding` and
`ass_radar.relay.map_alignment`, but it is not in the declared dependencies.
Install it yourself (`pip install pillow`) if you use the GUI or the pathfinder.

## Install

```bash
pip install .
```

For development, use an editable install:

```bash
python -m pip install -e .
```

On Windows with the optional features:

```powershell
python -m pip install -e ".[transparent-windows,gamepad-windows]"
python -m pip install pillow
```

## Quick start

```python
from ass_radar.events import RadarEvent, RadarEventBus

bus = RadarEventBus()

def on_event(event: RadarEvent) -> None:
    print(event.kind, event.code)

subscription = bus.subscribe(on_event)
bus.publish(RadarEvent(kind="player", code=42, parameters={"x": 1, "y": 2}))
subscription.unsubscribe()
```

Live relay with the radar window:

```bash
python -m ass_radar.relay.udp_proxy --upstream-host <game-server-host> --gui
```

See [getting-started.md](getting-started.md) for the full first run.

## Repository layout

```
.
|-- app.py                     Gradio Russian-to-English translator (separate tool)
|-- ass_radar/                 The package
|   |-- events.py              Event model and bus
|   |-- event_path_stats.py    Publication counters
|   |-- product_events.py      Route tables and resolution
|   |-- player_positions.py    Trust and plausibility gates
|   |-- mobile_core.py         Marker state, snapshot, catalog, adapter
|   |-- photon/                Protocol decode and crypto
|   `-- relay/                 Relay, GUI, pathfinding, gamepad, casting
|-- docs/                      This documentation
|-- tests/                     unittest suite (95 tests)
|-- zones.json                 Zone metadata (1423 entries)
|-- item_names.txt             Item id to internal name (12255 lines)
|-- Maps/                      Map images and height masks
|-- README.md                  Short overview
`-- TODO.md                    Open work list
```

## Documentation rules

- Every code example in these pages was checked against the source.
- Constants are written with their exact values.
- Where a behaviour is Windows-only, the page says so.
- Where a page describes a window you cannot see in a test run, it says the
  window was not viewed.

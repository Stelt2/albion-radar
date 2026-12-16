# ass_radar

ass_radar is a Python package for working with Albion-style Radar event capture, relay processing, and Photon packet parsing.

## Features

- event bus and runtime source tracking
- relay and mobile-state processing helpers
- Photon packet parsing utilities
- explicit type annotations and typed-package metadata

## Installation

```bash
pip install .
```

For local development:

```bash
python -m pip install -e .
```

## Quick start

```python
from ass_radar.events import RadarEvent, RadarEventBus

bus = RadarEventBus()


def on_event(event: RadarEvent) -> None:
    print(event.kind, event.code)

sub = bus.subscribe(on_event)

bus.publish(RadarEvent(kind="player", code=42, parameters={"x": 1, "y": 2}))
sub.unsubscribe()
```

## Package layout

- `ass_radar.events`: event bus and runtime metadata
- `ass_radar.mobile_core`: mobile radar state and routing
- `ass_radar.player_positions`: position trust and validation helpers
- `ass_radar.product_events`: product event definitions
- `ass_radar.photon`: Photon protocol parsing and encryption helpers
- `ass_radar.relay`: relay/processor support

## Documentation

The full documentation is in `docs/`. Start with the hub:

- `docs/index.md`: what the project does, module map, requirements
- `docs/getting-started.md`: install, the four run modes, first checklist
- `docs/architecture.md`: layers, data flow, threads, trust boundaries
- `docs/events.md`: event model, bus, path stats, route tables
- `docs/photon.md`: framing, deserializer, encryption, handshake, XOR positions
- `docs/relay.md`: command line, UDP sessions, transparent mode, pipeline
- `docs/mobile-core.md`: marker state, snapshot schema, catalog schema, adapter
- `docs/gui.md`: radar window, auto move, combat, alerts, settings
- `docs/maps-and-pathfinding.md`: `zones.json`, `Maps/`, map transform, A*
- `docs/configuration.md`: every setting, option, path and limit
- `docs/testing.md`: how to run the tests and what they prove
- `docs/troubleshooting.md`: symptom, cause and fix
- `docs/api.md`: API reference with signatures
- `docs/appendix.md`: data files, the Gradio helper, versioning, licence
- `docs/second_desktop.md`: second Windows desktop setup

## Live UDP relay

Run a local UDP relay on port 5056 and point the game client at this machine's address:

```bash
python -m ass_radar.relay.udp_proxy --upstream-host <game-server-host>
```

The relay forwards to UDP port 5056 by default and runs both traffic directions through a per-client Photon processor. Override the listen or upstream ports with `--listen-port` or `--upstream-port` when needed. The upstream host must be supplied because the server address is not fixed by this package.

For transparent redirection of local Windows traffic (without changing the game client target), install the optional packet-diversion dependency and run the terminal as Administrator:

```powershell
python -m pip install -e ".[transparent-windows]"
python -m ass_radar.relay.udp_proxy --upstream-host 193.169.238.186 --transparent
```

Transparent mode intercepts local IPv4 UDP traffic to the selected upstream address and port. It requires Administrator privileges and WinDivert support; stop the relay with Ctrl+C to release the packet filter.

### Virtual gamepad navigation

On Windows, install the optional virtual gamepad dependency and the ViGEmBus driver:

```powershell
python -m pip install -e ".[gamepad-windows]"
```

Start the relay GUI with `--gui`. The **Start game** button starts the game client. It shows **Starting…** and stays disabled until the radar feed is live or 60 seconds pass, so one press starts one client. Give its full path with `--game-path <path to the game program or its folder>`; without that option the GUI looks in the usual install folders. Then right-click a resource (or let the pathfinder choose the nearest one) and click **Start auto move** to send its path directions through a virtual Xbox 360 controller. The tier boxes in the Tiers row limit auto pathing: tick T1 to T8 under a resource type to use only those tiers of that type, or leave a type with no box ticked to use all its tiers. The **Enchant** row picks the enchantment: 0 is a base node, and 1 to 3 are T4.1, T4.2 and T4.3. A node matches T4 when its base tier is 4, whatever its enchantment; the enchant boxes then pick the `.1` part. Leave every enchant box clear to use all enchantments. The **Radar filter** section has the same tier and enchant boxes for the map: a resource marker shows only when its tier and enchantment are ticked, or when no box is ticked for them. The radar filter only hides markers and does not change which nodes auto move picks. The game must accept XInput controllers. Auto movement is off by default. On arrival, the GUI checks the damage-based `underAttack` flag and plays its alert bell if set, and taps right bumper. It keeps pressing while the node reports charges left, so a node with several charges drains fully. It stops when the node leaves the radar or reports no charges left, or when no charge leaves the node after several tries (the relay can keep a spent node in its list for up to 3 minutes). It then taps left-stick click, waits 0.5 seconds, and picks the next node only after the gather ends. Click **Stop auto move** to stop; the controller is neutralized when there is no valid path, radar snapshots go stale, or the GUI closes.

A fight pauses auto move. While the radar flag `underAttack` is set, the pad sends no stick input and no gather press, and a standstill during the fight is not read as a blocked route. When the flag clears, travel sends the same route again, and a harvest that the game canceled starts again on the same node. If the fight dismounted the character, the bot first walks back to the spot where the mount stayed, presses the interact key (right bumper), and waits up to 2 seconds for the mount flag. It tries 3 times, then logs the reason and carries on on foot.

### Combat casting

Tick **Cooldown-aware casting** on the **COMBAT** tab to cast combat spells during auto move. When the radar sets `underAttack`, the GUI presses X, Y and B in order, each after its local cooldown ends. Only a drop in your health sets `underAttack`; health regeneration and a rising health value never start a cast. The pad holds each button for 0.25 s and sends no stick input while it is held. A spell's cooldown starts when its last button press ends. The cast-time field is the wait until the next cast, so a long cast is not cut off by another spell. The **COMBAT** tab has one row per spell: turn it on or off, set its cooldown and the wait until the next cast, and tick **CONFIRM** when the game needs a second button press to cast the spell. X, Y and B are the main-hand spell slots in the Albion controller layout. The caster uses local timers because the radar snapshots carry no cooldown data.

The GUI saves all tick boxes, the resource filter, the tier choices, the zoom and the combat timers in `~/.ass_radar/settings.json`. It loads them on start and saves each change.

The **Overview** tab shows the inventory totals and a session row: the session time, the items gained in the session, and the items per hour. The session starts when the window opens. Press **Reset session** to start the timer and the count again, so two runs with different tier choices can be compared. The hourly rate shows a dash until one minute has passed.

### Second desktop on Windows

The game and the radar can run on a second Windows desktop of the same PC, so the main desktop stays free. This needs a second Windows user, RDP Wrapper CnC and a Remote Desktop connection to `127.0.0.2` at 1920x1080. The code cannot install that setup, but it checks it:

```bash
python -m ass_radar.relay.second_desktop
```

It reads the machine state and lists what is missing, then exits with 0 when the setup is ready and 1 when it is not. Add `--json` for JSON output. See `docs/second_desktop.md` for the steps and the limits: mouse look does not work in the remote desktop, do not minimise the remote window, and keep a screen or a virtual display active.

## Type checking

The package includes a `py.typed` marker so type checkers can treat it as a typed library. The package requires Python 3.10 or newer, and the type checker settings in `pyproject.toml` target Python 3.11. Check it with `mypy ass_radar` or `pyright ass_radar`.

## Tests

Run the test suite from the repository root:

```bash
python -m unittest discover -s tests
```

Do not add `-t .`: the `tests` folder has no `__init__.py`.

## License

This project is currently distributed as source code for local use and modification. Update the license metadata in `pyproject.toml` before redistributing publicly.

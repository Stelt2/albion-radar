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

Start the relay GUI with `--gui`, then right-click a resource (or let the pathfinder choose the nearest one) and click **Start auto move** to send its path directions through a virtual Xbox 360 controller. The game must accept XInput controllers. Auto movement is off by default. On arrival, the GUI checks the damage-based `underAttack` flag and plays its alert bell if set, taps right bumper, and waits for that resource to disappear (up to 30 seconds). It then taps left-stick click, waits 2 seconds, and navigates to the next selected resource. Click **Stop auto move** to stop; the controller is neutralized when there is no valid path, radar snapshots go stale, or the GUI closes.

## Type checking

The package includes a `py.typed` marker so type checkers can treat it as a typed library. The project is configured for Python 3.11+ and can be checked with `mypy` or `pyright`.

## License

This project is currently distributed as source code for local use and modification. Update the license metadata in `pyproject.toml` before redistributing publicly.

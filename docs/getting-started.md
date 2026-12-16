# Getting started

This page takes you from a clean copy of the repository to a running radar
window. Read [architecture.md](architecture.md) next if you want to know why the
steps look like this.

## 1. Check the requirements

| Item | Need |
| --- | --- |
| Python | 3.10 or newer |
| Operating system | Windows for transparent mode, the gamepad and the game launcher; other systems can run the relay, the state model and the tests |
| Network | The game client and the relay must see each other; UDP port 5056 is the default |
| Game | A game that speaks the Photon protocol and accepts an XInput controller (for auto move) |

Use a virtual environment so the install does not touch other projects:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows Git Bash
# .venv\Scripts\activate         # Windows cmd or PowerShell
```

## 2. Install

```bash
python -m pip install -e .
```

Transparent mode and the virtual gamepad are optional extras:

```powershell
python -m pip install -e ".[transparent-windows]"
python -m pip install -e ".[gamepad-windows]"
```

The GUI and the pathfinder need Pillow, which the project does not declare:

```bash
python -m pip install pillow
```

The gamepad extra also needs the **ViGEmBus** driver. Install it once. Without
the driver, `VirtualXboxGamepad()` raises a `RuntimeError` that names the driver.

## 3. Choose a run mode

There are four modes. Start with the simplest one that answers your question.

| Mode | Command | What you get |
| --- | --- | --- |
| Relay only | `python -m ass_radar.relay.udp_proxy --upstream-host HOST` | Text radar state in the console |
| Relay with JSON | Add `--output snapshot` | One compact JSON snapshot per change |
| Relay with window | Add `--gui` | The radar window, map, overview and combat tabs |
| Transparent | Add `--transparent` and run as Administrator | The local client is redirected without a client change |

### Mode 1: plain relay

Start the relay on this machine:

```bash
python -m ass_radar.relay.udp_proxy --upstream-host <game-server-host>
```

The relay listens on UDP port 5056 and forwards to port 5056 of the upstream
host. Point the game client at this machine.

You can change the ports when they clash:

```bash
python -m ass_radar.relay.udp_proxy \
  --upstream-host <game-server-host> \
  --listen-port 6056 \
  --upstream-port 5056
```

The console prints one readable block per change:

```
[rev 41] zone=Lymhurst you=(12.0, -30.5) hp=1200/1200 | players=2 mobs=0 resources=7 chests=0 objects=0
  player: Name [Guild] @ (14.2, -28.0) hp=1200/1200 ip=1300 mounted
  resource: log T5.2 @ (18.0, -40.0)
```

Use `--output raw` to print the raw radar event dictionaries instead.

### Mode 2: JSON snapshots

```bash
python -m ass_radar.relay.udp_proxy --upstream-host HOST --output snapshot
```

Each line on standard output is one `marker_snapshot_v1` document. The schema is
in [mobile-core.md](mobile-core.md). This mode is for a second consumer, such as
a phone app or a logger.

### Mode 3: the radar window

```bash
python -m ass_radar.relay.udp_proxy --upstream-host HOST --gui
```

The window title shows the upstream host and port. The tabs are **Radar**,
**Overview** and **Combat**. The header pill shows `RADAR WAITING`, `RADAR LIVE`
or `RADAR STALE`.

To limit the map drawings, pass a mask or a mask folder:

```bash
python -m ass_radar.relay.udp_proxy --upstream-host HOST --gui --mask ./Masks
```

See [gui.md](gui.md) for each control.

### Mode 4: transparent redirection

Transparent mode captures the client traffic without a client change. It needs
Windows, Administrator rights and `pydivert`.

```powershell
python -m ass_radar.relay.udp_proxy --transparent --upstream-host 193.169.238.186
```

With no `--upstream-host`, or with `--upstream-host auto`, the relay learns the
upstream address from the first packet of each client and follows zone changes.
The WinDivert filter in that case is:

```
outbound and !impostor and udp and (udp.DstPort == 5056 or udp.SrcPort == 5056)
```

Stop the relay with Ctrl+C. This releases the packet filter.

## 4. A first run checklist

1. Start the relay in mode 1. The console prints
   `UDP relay listening on 0.0.0.0:5056, forwarding to HOST:5056 (output=human)`.
2. Start the game and log in.
3. Watch for `[rev ...] zone=...` lines. If the zone stays `unknown`, the
   packets are not arriving: check the client target, the port and the firewall.
4. Switch to `--gui` when the state updates.
5. Right-click a resource on the map to select it. Click **Start auto move**.
   The character walks to the node and gathers it.
6. Open **Overview** to see the inventory totals and the session rate.
7. Tick **Cooldown-aware casting** on **Combat** if you want spells during a
   fight.

## 5. Start the game from the window

Give the game path once, either as a file or as its folder:

```bash
python -m ass_radar.relay.udp_proxy --gui --upstream-host HOST --game-path "C:/Games/AlbionOnline"
```

Without `--game-path`, the launcher looks for `Albion-Online_BE.exe` in
`%PROGRAMFILES%` and `%PROGRAMFILES(X86)%`, including the Steam library path.
The **Start game** button disables itself after one press and shows
`Starting...`. It frees itself when the radar feed is live, or after 60 seconds.

## 6. Run the tests

```bash
python -m unittest discover -s tests
```

Do not add `-t .`. The `tests` folder has no `__init__.py`, so discovery with a
top-level directory fails. Details and the covered behaviour are in
[testing.md](testing.md).

## 7. Check a second desktop (optional)

```bash
python -m ass_radar.relay.second_desktop
```

The command reads the machine state and exits with 0 when the setup is ready.
Add `--json` for machine-readable output. The steps are in
[second_desktop.md](second_desktop.md).

## Common first-run problems

| Symptom | Likely cause |
| --- | --- |
| `--upstream-host is required unless --transparent is set` | Add the host, or use `--transparent` |
| `install transparent-mode support with: ...` | `pydivert` is missing |
| `transparent UDP redirection requires an Administrator terminal` | Start the terminal as Administrator |
| `Could not create the virtual Xbox controller` | Install or repair ViGEmBus |
| `game client not found` | Pass `--game-path` |
| Window opens but no map image | `Maps/` is missing or the zone has no image |
| `RADAR WAITING` for a long time | No packets arrive; see step 3 |

More cases are in [troubleshooting.md](troubleshooting.md).

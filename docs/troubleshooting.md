# Troubleshooting

Find the symptom, then the likely cause and the fix. Each row names the message
or the behaviour you see.

## Start and install

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'ass_radar'` | The package is not installed | `python -m pip install -e .` in the repository root |
| `ModuleNotFoundError: No module named 'Crypto'` | `pycryptodome` is missing | `python -m pip install pycryptodome` |
| `ModuleNotFoundError: No module named 'PIL'` | Pillow is not installed | `python -m pip install pillow` |
| `--upstream-host is required unless --transparent is set` | No server host and no transparent mode | Add `--upstream-host HOST` |
| `UDP ports must be between 1 and 65535` | A bad port value | Use a port in range |
| `idle timeout must be positive` | A zero or negative timeout | Use a positive float |
| `--gui requires --output human or snapshot` | `--gui` with `--output raw` | Remove `--output raw` |
| `invalid mobile catalog ...` | The catalog file breaks the schema | See the catalog rules in [mobile-core.md](mobile-core.md) |

## Relay and packets

| Symptom | Cause | Fix |
| --- | --- | --- |
| The console prints nothing | The client does not send to this machine | Point the client at the relay address and port |
| `no upstream target recorded for <addr>` | No `--upstream-host` and no transparent mode | Add the host |
| `could not open upstream UDP flow ... : <error>` | Bad host, blocked port or no route | Check the host, DNS and firewall |
| `stopping unsafe UDP flow for <addr>: <error>` | The crypto layer could not keep the stream | Restart the relay; check the log for a desync reason |
| `encrypted payload cannot be translated after active transport rewrite` | A key is missing after a rewrite | Restart the relay, or reconnect the client |
| `delayed fragment transport packets were retired before completion` | A fragment was lost | Restart the relay; a UDP loss is not recoverable mid-stream |
| `RADAR WAITING` and no revision line | No decodable packet yet | Check the port, then use `--verbose` |
| Zone stays `unknown` | No join response reached the relay | Check both directions; a one-way capture cannot work |
| `WinDivert active; filter: ...` never appears | Transparent start failed | See the next three rows |
| `transparent UDP redirection is only available on Windows` | Wrong OS | Use the forward mode |
| `transparent UDP redirection requires an Administrator terminal` | No elevation | Start an Administrator terminal |
| `install transparent-mode support with: ...` | `pydivert` is missing | Install the `transparent-windows` extra |

## Positions

| Symptom | Cause | Fix |
| --- | --- | --- |
| Players show, positions are odd | The XOR key is not known yet | Wait for a key sync event after login |
| `move_missing_key` in diagnostics | Event 3 arrived before event 600 or 602 | Wait for the next key sync; a zone change usually sends one |
| Players missing but mobs show | The position source is not trusted | Check `metadata.position_source` in `--output raw` |
| A player disappears after a few seconds | The stale rule dropped it | It was farther than 80 units and quiet for 5 s; expected |
| A player stays for 5 minutes after leaving | The near rule kept it | The remove event did not arrive; expected near you |

## Map and drawing

| Symptom | Cause | Fix |
| --- | --- | --- |
| No map image | `Maps/` is missing, or the zone has no image | Add the image, or accept the plain background |
| The window is empty | No snapshot yet, or the zone has no bounds | Check the feed pill |
| A resource icon is not where the game shows it | The mask or the map image does not match the zone | Replace the image or its `_height.png` |
| Routes go through walls | The zone has no mask, or the map image was used as a mask | Add `<stem>_height.png` or pass `--mask` |
| The mask layer covers the map | The mask marks more blocked pixels than you expect | Check the threshold and the mask file |
| Labels overlap | Too many markers | Use the RADAR FILTER chips |

## Auto move

| Symptom | Cause | Fix |
| --- | --- | --- |
| **Start auto move** does nothing | **Path to resource** is off, or no snapshot | Turn the option on and wait for a live feed |
| `Could not create the virtual Xbox controller` | ViGEmBus is missing or broken | Install or repair the driver |
| The pad exists but the game ignores it | The game does not accept XInput, or the pad was not woken | Restart auto move; `wake()` runs on creation |
| The character runs into a wall | Bad mask, or a zone with no mask | Fix the mask |
| The character stops at a node it cannot reach | A* found no route | The node is marked unreachable for 45 s |
| The node is skipped | It reported zero charges | Expected: status `Skipping ...: no charges left` |
| The bot walks to a node that is gone | The radar can keep a spent node for 3 minutes | Press **Repath**, or let the dry-press limit skip it |
| The gather loops on an empty node | No charge change and no item growth | The bot stops after 12 presses, 4 dry presses or 120 s |
| The route stops during a fight | A fight pauses movement on purpose | Wait for the flag to clear |
| The character stays dismounted | The mount return failed 3 times | The status shows the reason; the bot carries on on foot |
| The map jumps on a zone change | Expected: the zone, path and selection reset | None needed |

## Combat

| Symptom | Cause | Fix |
| --- | --- | --- |
| No spell is cast | Casting off, auto move off, or no `underAttack` | Enable all three |
| Spells stop after one | The cooldown is longer than the fight | Lower the cooldown to the real value |
| Health rises but combat starts | Regeneration does not set the flag | Check the health event codes; only a drop starts a fight |
| A spell needs a second press | The game asks for a confirmation | Tick CONFIRM on that row |
| A cast is cut off | `next cast` is too short for the cast time | Raise the value |

## Overview

| Symptom | Cause | Fix |
| --- | --- | --- |
| Items / hour shows a dash | Less than 60 s, or no items | Wait, or gather something |
| Counts are too high | The session counted the starting inventory | Press **Reset session** after login |
| Counts are too low | The item was already in the inventory | The count adds growth, not totals |
| Names show as ids | `item_names.txt` is missing or has no entry | Put the file beside `zones.json` |

## Second desktop

| Symptom | Cause | Fix |
| --- | --- | --- |
| `RDP Wrapper is not installed or not running` | The service is missing | Install RDP Wrapper CnC |
| The service is stopped | The service did not start | `sc start rdpwrap` |
| The ini has no entry for the build | A Windows update changed `termsrv.dll` | Replace `rdpwrap.ini`, or install a newer release |
| Session count is 1 | Only one logon | Connect as the second user |
| `This window: Local desktop` | The check runs on the main desktop | Run it inside the remote window |
| Screen size is not 1920x1080 | The remote window size is wrong | Set the size, then check again |
| Mouse look does not work | A known limit of the remote desktop | Use auto move, which drives the pad |
| The remote window goes black | It was minimised | Keep it open, or move it to the edge |
| The remote session drops | The screen slept | Use a virtual display, or stop screen sleep |

The full setup is in [second_desktop.md](second_desktop.md).

## Tests

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ImportError: Start directory is not importable` | `-t .` was used | Run `python -m unittest discover -s tests` |
| `ModuleNotFoundError: test_gather_flow` | Discovery started outside `tests/` | Start in `tests/` |
| A GUI test needs a display | A bare object was not used | Follow the helpers in `tests/test_gather_flow.py` |

## Diagnostics to collect

When you report a problem, include:

1. The full console output with `--verbose`.
2. The output mode used (`human`, `snapshot` or `raw`).
3. The zone name and the revision number when it stopped.
4. The `settings.json` file, with no personal data.
5. The result of `python -m ass_radar.relay.second_desktop --json` on Windows.

Do not attach raw captures that contain keys, tokens or account data.

## Related reading

- [relay.md](relay.md): the diagnostic types and their meanings.
- [photon.md](photon.md): desync and fragment reasons.
- [gui.md](gui.md): the auto-move rules behind each symptom.

# TODO

Work list for this project. Two rules:

- One item per line, as a checkbox: `- [ ] ...`.
- Write one clear result per item. Example: `- [ ] Fix: zone map does not load when zones.json is empty`.

To mark an item done, change `[ ]` to `[x]`. Add new items at the end of a section. Move an item to another section if it fits better there.

## How to use this list with the agent

- Add an item: write it in your message, for example "add to TODO.md: map is empty when zones.json has no data".
- Do one item: name its text, for example "do the map item in TODO.md".
- Do several items: name them in order, for example "do the first two items under Bugs".
- Do all open items: write "work through TODO.md".
- Change an item: give the old text and the new text.
- Remove an item: give its text and write "remove it".
- The agent marks an item `[x]` only after the change is made and checked.

## Bugs

Bugs that give a wrong result or an error.

- [x] Auto pathing cannot connect to the gamepad on the first Start after the script starts. It works when you press Start auto move again.

## Fixes

Small changes to make the current code better.

- [ ] 

## Features

New work that is not a bug.

- [x] GUI: add a tier choice for each resource type. Each type (fiber, hide, log, ore, rock) has its own set of tier boxes, T2 to T8, and you can tick more than one tier at a time. Auto pathing then uses only the ticked tiers of the selected type. With no tier ticked for a type, all tiers of that type are used.
- [x] Priority per node type: a setting for the order of node types, so T5 and rare nodes go first and low tiers last.
- [ ] GUI: run in the background on Windows. Add a global key binding to start and stop auto move, and a Hide mode that keeps the radar alive in the tray. Auto move then works while the game has focus and the radar window is not in front.
- [x] GUI: pre-path during gathering. When a node is being gathered, pick the next node and compute its path in the same tick, then start travel with that path ready. This removes the pause after a node is depleted.
- [ ] GUI: draw a node icon for each resource in place of the plain square. Use one icon per type (fiber, hide, log, ore, rock) and keep the filter and the labels as they are.
- [x] GUI: show the zoom level as a percent next to the zoom slider. Add a label that follows the slider.
- [x] GUI: remember the window size and the last zoom between runs. Save them to a small settings file and load them on start.
- [ ] Resume after restart: save the current target and the rest of the route, so a crash or a restart does not lose the run.
- [x] GUI: press Esc to stop auto movement. A keyboard shortcut is a quick safety stop.
- [ ] Pause button on the controller: one button press stops all input to the game at once, and the same button resumes.
- [x] GUI: show the auto move phase and target in the status bar: travel, gathering, or post-gather, plus the resource name.
- [x] Start the game from the GUI: add a button that starts the game client.
- [x] GUI: handle battles during auto move. When the character is attacked, stop the route, fight back, and continue to the next resource when the fight ends.
- [x] GUI: add a sound settings panel with a volume control, a mute button and a test button for the fight and gather bells.
- [x] OVERVIEW: show items per hour and the session time, so different tier choices can be compared.
- [ ] Player count graph: show the number of players on the map over time, so crowded times are visible.
- [ ] GUI: add an item watch list. Tick item names from item_names.txt, and the radar marks only those items.
- [x] GUI: alert when a player comes within a set distance. Play a bell, flash the header and show the distance.
- [x] Rare node alert: a sound and a flash when a rare node or a boss shows up on the radar.
- [x] Overlay mode: a small always-on-top window that shows only the map and the alerts, so it does not cover the game. The window is `ass_radar/relay/overlay.py`, the OVERLAY rail section has the switch, the size and the opacity, and the values are saved under the `overlay` key.
- [x] Distance and time to target: show how far the current node is and how long the walk to it takes.
- [ ] Walk speed calibration: measure the real walking speed on each map, so the distance and time to target are correct.
- [x] Walk to a clicked point: click a spot on the map that is not a node and the character walks to that spot.
- [ ] Cross-map walking: pick a spot far away across the map and the character walks there in one trip.
- [x] Path preview: draw the route for a target and show it on the map, without moving the character.
- [ ] Background second desktop (RDP Wrapper route): run the radar on a hidden second Windows desktop on the same PC, so the game and the radar keep running while the main desktop stays free. Code part done: `python -m ass_radar.relay.second_desktop` checks the setup and `docs/second_desktop.md` has the steps. The machine setup below is left to do. Setup: make a second Windows user with a password. Install RDP Wrapper CnC so more than one user can be logged in at once. Turn off antivirus during the install, then turn it on again. Connect with Remote Desktop (1Remote or the built-in one) to 127.0.0.2 as that user, at 1920x1080. Limits: mouse look does not work in the remote desktop, do not minimise its window, and a screen or a virtual display must stay active.
- [ ] Auto move: detect a full inventory or weight limit, stop and show a warning.
- [ ] Bag full handling: stop gathering, walk to a fixed drop point, then carry on with the route.
- [ ] Second drop point: a drop point for each map, so a full bag is emptied on the current map.
- [ ] Auto move: recover from a stuck position. After a set time with no movement, step aside or compute a new path before the node is marked unreachable.
- [ ] Auto move: multi-stop route. Pick 3 to 5 nodes and visit them in one trip, in nearest-neighbour order.
- [x] COMBAT: save the spell settings as named presets for each weapon set, and switch a preset with one dropdown.
- [ ] Skill timers: show the time until each combat skill is ready again, and do not cast early.
- [x] Add a debug log file in ~/.ass_radar/logs for later checks of a failed session.
- [ ] Record the screen when a step fails: keep the last few seconds of the view when a gather or a path fails, so the cause is visible. Save it next to the run log.
- [x] Crash report file: when the app closes with an error, write a short file with the last action and the error.

## Notes

Decisions and context that do not belong to one item.

- Background run: the GUI binds only mouse events, and the window close button stops the gamepad (`_close_window`). A Hide button must keep the gamepad and the poll loop alive. No hotkey or tray package is in `pyproject.toml`.
- Gather end: the bot keeps pressing while the node keeps charges. The radar feed now carries the node charge count (`amount`), added in `mobile_core._resource` and `_resource_state` and exported by `_snapshot_bucket`. The gather ends when the target leaves the radar list, reports 0 charges, or when the safety limits pass with no charge drop (`GATHER_MAX_DRY_PRESSES`, `GATHER_MAX_PRESSES`, `GATHER_MAX_SECONDS`); the status line then shows the node and the charges left. `T5_WOOD` maps to the radar node type `log` in `_item_resource_type`.
- Order after arrival: `_update_resource_path` starts the gather at once with `_begin_gathering`, which sets the status `Gathering T5 log`. The next node is picked only after the gather ends: `_update_gathering` leaves `post_gather` and then calls `_prepare_next_path` and `_apply_prepath`. The poll steps a gather or a remount on every tick, not only when the view changes. A node that reports 0 charges at arrival is skipped with the status `Skipping T5 log: no charges left`. `tests/test_gather_flow.py` covers the order.
- Window size and zoom: the zoom is saved in `~/.ass_radar/settings.json` and loaded on start (`_collect_settings` and `_apply_settings`). The window size is not saved yet, so the window size item stays open.
- Tier choice: done. `_tier_vars` holds one box per type and tier (T2 to T8) in the GUI, `_ticked_tiers()` reads them, and `_item_matches_tiers()` keeps only the ticked tiers in `_select_target_resource`. An empty set for a type means all tiers of that type.
- Node icons: resources are drawn as a green square by `_draw_item` in `ass_radar/relay/gui.py`. A Tk canvas cannot scale an image, so draw each icon at a small fixed size, or keep a few sizes for the zoom range.
- Gamepad bug (fixed): the pad is now made by `_ensure_virtual_gamepad` with one retry, and `VirtualXboxGamepad.wake()` sends a first input so the game sees the new pad.
- Start game: `start_game` in `ass_radar/relay/gui.py` uses `ass_radar/relay/game_launcher.py`. The `--game-path` relay option gives the program path or its folder; without it the launcher checks the usual program folders, including the Steam install folder. One press disables the button and shows `Starting…`; the poll frees it when the radar feed is live or after `GAME_START_TIMEOUT_SECONDS` (60 s). A press while the game runs only sets a status line.
- Battle handling: the snapshot already carries `localPlayer.underAttack`, and `_check_under_attack_after_arrival` rings the bell when it is set. A combat dismount is handled by `_update_mount`: it records the spot when `localPlayer.mounted` drops during a fight, walks back after the fight, presses the interact key, and resumes the route. `MOUNT_WAIT_SECONDS` (2 s) is kept between tries, `MOUNT_MAX_TRIES` (3) and `MOUNT_RETURN_TIMEOUT_SECONDS` (20 s) stop a lost mount, and the status line shows each step. `mobile_core.snapshot` copies the `mounted` flag from the players bucket to `localPlayer`.
- Second desktop: the check is `ass_radar/relay/second_desktop.py` (`check_second_desktop`, `format_report`, `main`) with tests in `tests/test_second_desktop.py`. It reads `sc query rdpwrap` and `sc query TermService`, the Windows build from the registry, the `termsrv.dll` file version from PowerShell and its section in `rdpwrap.ini` (the .ini names Windows 10 22H2 sections `10.0.19041.<n>`, not by build 19045), the session count from `WTSEnumerateSessionsW` (`qwinsta` prints localised state words, so it is not parsed), `SM_REMOTESESSION` and the screen size; the setup wants 1920x1080. `tests/test_second_desktop.py` uses a fake command runner, so it runs on any OS. The machine setup (second user, RDP Wrapper CnC, the remote logon) is outside the code and stays open.
- Players and mobs that stand still: the game sends a move event only when an entity moves, so a still player or mob next to you sends no update. `mobile_core._expire_entities` now keeps a quiet player or mob that is within `_PLAYER_MOB_NEAR_DISTANCE` (80 units) of you for `_PLAYER_MOB_NEAR_TTL_MS` (5 min), and drops a quiet one farther away after `_PLAYER_MOB_FAR_TTL_MS` (5 s). A remove event (code 1) or a mob with health 0 still removes the marker at once. The old rule was one 3 s limit for all players and mobs, which hid them 3 s after they stopped moving.
- Session rate: done. The Overview tab has a session row with `_update_session_cards` (time, items, rate) and a `_reset_session` button. The timer starts with the window. The rate shows a dash until `SESSION_RATE_MIN_SECONDS` (60 s) pass. The item count adds the growth of each inventory amount, so it also counts loot and bought items.

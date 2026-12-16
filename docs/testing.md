# Tests

The project has one test suite: `unittest`, 10 files, 95 tests. It covers the
GUI logic, the pathfinder, the gamepad mapping, the settings file, the combat
caster and the second desktop check. It does not open a network socket, a Tk
window or a gamepad.

## Run the tests

From the repository root:

```bash
python -m unittest discover -s tests
```

Do not use `-t .`. The `tests` folder has no `__init__.py`, so a top-level
directory argument fails. This works too:

```bash
cd tests && python -m unittest discover -s .
```

One file:

```bash
python -m unittest discover -s tests -p "test_gather_flow.py"
```

The suite needs Python 3.10 or newer; it passes on 3.11.

## Test doubles

The GUI tests do not start Tkinter. They build a bare object:

```python
gui = RadarGui.__new__(RadarGui)
```

The helpers then set only the attributes the tested method reads. That is why
`make_gui()` in `tests/test_gather_flow.py` assigns variables, fake widgets,
locks and flags by hand.

| Double | Where | Purpose |
| --- | --- | --- |
| `FakeGamepad` | `test_gather_flow.py`, `test_combat_casting.py` | Records directions and button presses |
| `FakeButton` | `test_gather_flow.py`, `test_start_game.py` | Records text and state |
| `FakeRoot` | `test_gather_flow.py`, `test_player_alert.py` | Runs `after` callbacks at once |
| `FakeWidget` | `test_player_alert.py` | Records pack and forget calls |
| `FakeProcess` | `test_start_game.py` | Reports a running game |
| `FakeRunner` | `test_second_desktop.py` | Returns fixed command output |
| `launch_game` patch | `test_start_game.py` | Counts launch calls |

`test_mount_flow.py` imports `test_gather_flow`, so discovery must start in
`tests/`.

## What each file proves

| File | Tests | Behaviour |
| --- | --- | --- |
| `test_casting.py` | 4 | A spell starts ready; a cast waits hold plus cooldown; `penalize` never shortens a wait; `reset` clears all |
| `test_combat_casting.py` | 9 | The first ready spell fires on `underAttack`; no fight means no cast; the button releases after the hold; the next spell waits for the release; `cast_time` delays only the next cast; CONFIRM presses twice; a disabled spell is skipped; the off switch stops casting |
| `test_gamepad.py` | 2 | World directions rotate to screen axes; two directions normalise to full stick; an empty list releases the stick |
| `test_gather_flow.py` | 26 | Cluster gathering, cluster end, wrong-node presses, press limits, out-of-reach correction, unreachable marking, pre-path, blocked last leg, inventory growth, retry, zero charges, arrival range, dry-press limits, arrival order, empty-node skip, combat pause and resume |
| `test_mount_flow.py` | 9 | Dismount spot recording, mount flag fallback, path back, bumper press at the spot, wait reuse, retry limit, no stick while returning, stick release before the bumper |
| `test_pathfinding.py` | 5 | Walkable goal, goal inside the mask, goal in a separate pocket, far side of a wall, empty grid |
| `test_player_alert.py` | 7 | Nearest distance skips you; no players gives `None`; the pill shows and bells once; the bell repeats after the wait; out of range hides; disabled does nothing; the range clamps to 5..500 |
| `test_second_desktop.py` | 20 | Ready setup, missing and stopped services, missing ini, build not in ini, family-only section, registry fallback, service states, session counts, local desktop, wrong screen size, non-Windows, report text, exit codes |
| `test_settings.py` | 3 | Round trip creates folders; a missing file loads `{}`; broken JSON and non-objects load `{}` |
| `test_start_game.py` | 7 | One press starts one game; the button shows `Starting...` and disables; a second press is ignored; the feed frees the button; the timeout frees it; a running game is a no-op; a failed launch frees the button with an error |

## What the tests do not cover

| Area | Why |
| --- | --- |
| UDP relay end to end | Needs a game server and a game client |
| Photon parser and crypto | Needs real traffic; the modules are bounded by design |
| WinDivert rewrite | Needs Windows and Administrator |
| The Tkinter window itself | No window is opened; only methods are tested |
| The Android adapter | No real packets; the router is tested through snapshots |
| The catalog parser | No test supplies a catalog |
| `app.py` | A separate Gradio tool |

One real risk follows from the last point: a catalog that fails validation is
only found at run time, because the relay reads it before the window opens.

## Test data

- Snapshots are plain dictionaries that follow `marker_snapshot_v1`. See
  [mobile-core.md](mobile-core.md).
- The player and resource entries use the same keys as the real snapshot, for
  example `{"id": 1, "x": 10.0, "y": 10.0, "type": "log", "tier": 5}`.
- The clock is injected everywhere it matters (`clock_ms`, `clock`), so no test
  sleeps.

## Adding a test

1. Put the file in `tests/` with the name `test_<area>.py`.
2. Import the module under test directly; `tests` is not a package.
3. Build a bare `RadarGui` if the method touches the window.
4. Use a fake clock, not `time.sleep`.
5. Run the full discovery command once.

## Related reading

- [gui.md](gui.md): the behaviours above in full.
- [maps-and-pathfinding.md](maps-and-pathfinding.md): the A* cases.
- [troubleshooting.md](troubleshooting.md): what to check when a test fails.

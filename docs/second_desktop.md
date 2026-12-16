# Second desktop on Windows

Run the game and the radar on a second Windows desktop of the same PC. The main
desktop then stays free for other work. Windows allows one desktop per logon
session, so the second desktop is a second logon session, made with Remote
Desktop to the same PC.

The radar reads packets on this PC. Keep the game and the radar in the same
session, so both run in the remote window.

## What the code does and what you do

The code cannot install or start the setup below. It reads the machine state and
reports what is missing:

```bash
python -m ass_radar.relay.second_desktop
```

The command exits with 0 when the setup is ready, and 1 when something is
missing. Add `--json` for machine-readable output. The command only reads state,
never changes it.

## Setup steps

1. **Make a second Windows user.** Settings > Accounts > Other users > Add
   account. Give it a password. Remote Desktop rejects a blank password.
2. **Allow the second logon.** Windows allows one logon at a time. Install RDP
   Wrapper CnC so more than one user can be logged in at the same time
   (<https://github.com/stascorp/rdpwrap/releases>).
   - Turn off antivirus before the install. Antivirus software flags the
     installer.
   - Install, then turn antivirus on again.
3. **Check the install.** Run the check command above. It reads the version of
   `termsrv.dll` and looks for that version's section in `rdpwrap.ini`. When the
   entry is missing, replace `rdpwrap.ini` with the latest file from the RDP
   Wrapper project, or install a newer release.
4. **Connect.** Use Remote Desktop or 1Remote, and connect to `127.0.0.2` as the
   second user. Set the window to 1920x1080.
5. **Start the work in the remote window.** Start the relay GUI there, then start
   the game from the GUI **Start game** button (pass `--game-path` when the game
   is not in a usual install folder):

   ```bash
   python -m ass_radar.relay.udp_proxy --transparent --gui --game-path "C:/path/to/Game.exe"
   ```

6. **Check again.** Run the check command inside the remote window. It now reports
   `This window: Remote Desktop` and `Ready.` with no problem.

## Limits

- Mouse look does not work in the remote desktop. The radar drives the character
  with the virtual gamepad, so auto move still works.
- Do not minimise the remote window. A minimised window stops drawing. Keep it
  open, or move it to the edge of the screen.
- A screen or a virtual display must stay active on the PC that runs the remote
  session. When the physical screen turns off, the remote desktop can stop. Use a
  virtual display driver, or turn off screen sleep.
- The check reports the session count and the screen size. Run it after each
  Windows update, because an update changes the build number and can break the
  `rdpwrap.ini` entry.
- This is the RDP setup, not a tray icon or a global hotkey. Those are separate
  work items in `TODO.md`.

## What the check reads

| Read | Source |
| --- | --- |
| RDP Wrapper installed and running | `sc query rdpwrap` |
| Remote Desktop service | `sc query TermService` |
| `termsrv.dll` version and its `rdpwrap.ini` entry | `(Get-Item ...termsrv.dll).VersionInfo.FileVersion`, the .ini file. Windows 10 22H2 reports build 19045 but its file version is `10.0.19041.<n>`, and the .ini names sections by that file version. |
| Number of active logon sessions | `WTSEnumerateSessionsW` |
| This window is in a remote session | `GetSystemMetrics(SM_REMOTESESSION)` |
| Screen size | `GetSystemMetrics(0/1)` |

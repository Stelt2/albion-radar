"""Small text log and crash report for the radar app.

The log lives in ``~/.ass_radar/logs/run.log`` and holds one line per important
action. When the file grows past :data:`MAX_LOG_BYTES` it is moved to
``run.log.1`` and the older copy is dropped, so the log cannot grow without a
limit. A crash report is a short file in the same folder.
"""

from __future__ import annotations

import time
from pathlib import Path

LOG_DIR = Path.home() / ".ass_radar" / "logs"
LOG_NAME = "run.log"
BACKUP_SUFFIX = ".1"
MAX_LOG_BYTES = 1_000_000


def log_path() -> Path:
    """Return the full path of the current log file."""
    return LOG_DIR / LOG_NAME


def crash_report_path(now: float | None = None) -> Path:
    """Return the path of the crash report for the given time."""
    seconds = time.time() if now is None else now
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(seconds))
    return LOG_DIR / f"crash-{stamp}.txt"


def _rotate(path: Path) -> None:
    """Move the full log to its single backup slot."""
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    try:
        backup.unlink()
    except FileNotFoundError:
        pass
    path.replace(backup)


def append_log(action: str, detail: str = "", *, path: Path | None = None) -> bool:
    """Write one action line, and rotate the file when it is full."""
    target = log_path() if path is None else path
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and target.stat().st_size >= MAX_LOG_BYTES:
            _rotate(target)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{stamp} | {action}"
        if detail:
            line = f"{line} | {detail}"
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        return False
    return True

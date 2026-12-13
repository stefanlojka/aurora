"""The backup folder: which backups it holds and which are too old. Standard library only,
because the container's health check uses it too (workers/backup/healthcheck.py)."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

TARGET = Path("/backups")
# Written by scripts/backup-folder.sh on the computer itself. When a disk isn't connected, or a
# folder isn't shared with Docker's virtual machine, the container sees an empty folder that it
# can write to, and the backups would be lost. Then this file is missing.
MARKER = ".aurora-backup-folder"
# A missed backup is a problem after this time. The alert AuroraBackupOverdue uses it too.
MAX_AGE = timedelta(hours=36)
# Every backup is kept for a week, then one per week until it is five weeks old.
KEEP_ALL = timedelta(days=7)
KEEP_WEEKLY = timedelta(days=35)
# The newest ones always stay, however old. After a long break, or on a new machine that isn't
# restored yet, the first new backup must not cost all the old ones.
KEEP_LATEST = 7

_TIME = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"aurora-(\d{8}T\d{6}Z)\.tar\.age")


def name_for(moment: datetime) -> str:
    return f"aurora-{moment:{_TIME}}.tar.age"


def partial_for(name: str) -> str:
    return f".{name}.partial"


def is_connected(target: Path) -> bool:
    return (target / MARKER).is_file()


def backups(target: Path) -> dict[Path, datetime]:
    """Every complete backup and when it was made, from its name: a copied file has another time."""
    found = {}
    for path in target.iterdir():
        if match := _NAME.fullmatch(path.name):
            try:
                found[path] = datetime.strptime(match[1], _TIME).replace(tzinfo=UTC)
            except ValueError:
                continue  # digits that aren't a date: not one of ours
    return found


def newest(target: Path, now: datetime) -> datetime | None:
    """When the newest backup was made. One from the future, made while the clock was wrong,
    doesn't count: it would stop all backups until then."""
    if not is_connected(target):
        return None
    return max((made for made in backups(target).values() if made <= now), default=None)


def expired(target: Path, now: datetime) -> list[Path]:
    """The backups to remove. The newest one of a week stands for that week."""
    by_age = sorted(((path, made) for path, made in backups(target).items() if made <= now),
                    key=lambda item: item[1])
    of_week = {made.isocalendar()[:2]: path for path, made in by_age}
    return [path for path, made in by_age[:-KEEP_LATEST]
            if now - made >= KEEP_WEEKLY or (now - made >= KEEP_ALL and path not in of_week.values())]


def unfinished(target: Path) -> list[tuple[Path, float]]:
    """Backups being written, or left over from a crash, and the seconds since the last write."""
    found = []
    for path in target.glob(partial_for("aurora-*.tar.age")):
        try:
            found.append((path, time.time() - path.stat().st_mtime))
        except FileNotFoundError:
            continue  # just finished
    return found


def problem(target: Path, now: datetime) -> str | None:
    """None when the backups are up to date or one is being written, otherwise what is wrong."""
    if not is_connected(target):
        return f"not the prepared backup folder: {MARKER} is missing"
    if any(idle < 120 for _, idle in unfinished(target)):
        return None
    made = newest(target, now)
    if made is None:
        return "there is no backup"
    age = now - made
    return f"the newest backup is {age.total_seconds() / 3600:.0f} h old" if age > MAX_AGE else None

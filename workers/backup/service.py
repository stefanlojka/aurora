"""Back AURORA up every day (docs/operations/backups.md).

Looks every few minutes whether the newest backup is a day old. A fixed time of day would be
missed whenever the computer is off or asleep. A failed backup is tried again at the next look.
Old backups are removed only while there is a recent one.

Without a public key it stays idle and reports that backups are off (alert AuroraBackupsOff),
so that AURORA starts without one. It never writes an unencrypted backup.

Usage: python -m workers.backup.service
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from prometheus_client import REGISTRY, start_http_server
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

from app.core.logging import configure_logging
from app.core.storage import ObjectStorage, StorageError, get_storage
from workers.backup import folder
from workers.backup.create import BackupError, create

CHECK_SECONDS = 600
DUE_AFTER = timedelta(hours=24)
LEFTOVER_SECONDS = 24 * 3600

log = logging.getLogger("aurora.backup")


class BackupMetrics(Collector):
    """Read from the folder at every scrape, so backups made by hand count too."""

    def __init__(self, target: Path, enabled: bool):
        self.target, self.enabled = target, enabled

    def collect(self) -> Iterator[GaugeMetricFamily]:
        yield GaugeMetricFamily("aurora_backup_enabled", "1 when a backup key is set",
                                value=int(self.enabled))
        if self.enabled:
            try:
                made = folder.newest(self.target, datetime.now(UTC))
            except OSError:
                made = None
            yield GaugeMetricFamily("aurora_backup_last_success_timestamp_seconds",
                                    "When the newest backup was made, 0 without one",
                                    value=made.timestamp() if made else 0)


def run_once(target: Path, public_key: str, storage: ObjectStorage, **options) -> None:
    """Make a backup if one is due, then remove the old ones."""
    now = datetime.now(UTC)
    made = folder.newest(target, now)
    if made is None or now - made >= DUE_AFTER:
        path, objects = create(target, public_key, storage, **options)
        log.info("backup made", extra={"file": path.name, "objects": objects, "bytes": path.stat().st_size})
    # From here on there is a backup less than a day old.
    for path in folder.expired(target, datetime.now(UTC)):  # later than the backup just made
        path.unlink()
        log.info("old backup removed", extra={"file": path.name})
    for path, idle in folder.unfinished(target):
        if idle > LEFTOVER_SECONDS:
            path.unlink()
            log.info("unfinished backup removed", extra={"file": path.name})


def check(target: Path, public_key: str, storage: ObjectStorage, **options) -> bool:
    """One look. A failure is logged and never ends the service."""
    try:
        run_once(target, public_key, storage, **options)
    except (BackupError, StorageError, OSError) as exc:
        log.error("backup failed", extra={"error": str(exc)})
        return False
    except Exception:
        log.exception("backup failed")
        return False
    return True


def main() -> None:
    configure_logging("aurora-backup", os.environ.get("AURORA_LOG_LEVEL") or "INFO")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # a backup being written is removed
    public_key = os.environ.get("AURORA_BACKUP_PUBLIC_KEY", "")
    REGISTRY.register(BackupMetrics(folder.TARGET, bool(public_key)))
    start_http_server(int(os.environ["WORKER_METRICS_PORT"]))
    if not public_key:
        log.warning("backups are off: run `make backup-key`, then `make up`")
    while True:
        if public_key:
            check(folder.TARGET, public_key, get_storage())
        time.sleep(CHECK_SECONDS)


if __name__ == "__main__":
    main()

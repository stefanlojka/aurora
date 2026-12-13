"""Container health check for the backup service (docker-compose.yml), like workers/healthcheck.py.

Exits 0 when the newest backup is recent, one is being written, or backups are off; 1 otherwise.

Usage: python -m workers.backup.healthcheck
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime

from workers.backup import folder


def main() -> int:
    problem = None
    if os.environ.get("AURORA_BACKUP_PUBLIC_KEY"):
        try:
            problem = folder.problem(folder.TARGET, datetime.now(UTC))
        except OSError as exc:
            problem = f"can't read the backup folder: {exc.strerror}"
    print(problem or "healthy")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())

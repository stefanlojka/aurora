"""Container health check for the workers and the scheduler (docker-compose.yml).

    python -m workers.healthcheck worker      # its own metrics endpoint shows a recent heartbeat
    python -m workers.healthcheck scheduler   # beat has ticked recently

Exits 0 when healthy, 1 otherwise. Only the standard library is used: this runs every few
seconds, and importing Celery each time would cost more CPU than some workers use when idle.

A worker's metrics endpoint starts once its code is imported and its processes are started
(workers/runner.py; for maintenance, when Celery reports it ready), so a worker that can't import its
code never becomes healthy. Afterwards the heartbeat shows that the main process runs; it doesn't show
that a stage can finish (the queue and stuck-run alerts do).
"""

from __future__ import annotations

import os
import re
import sys
import time
import urllib.request
from pathlib import Path

# The same limit as the AuroraWorkerHeartbeatStale alert. Workers report every 15 s; beat ticks
# at least every 60 s, the interval of its most frequent job.
MAX_AGE_SECONDS = 120
# Written by workers.maintenance.beat on every tick. /tmp is a tmpfs, empty at every start.
BEAT_FILE = Path("/tmp/aurora-beat-tick")  # noqa: S108 - the container's own tmpfs

_HEARTBEAT = re.compile(r"^aurora_worker_last_heartbeat_timestamp\{[^}]*\} (\S+)$", re.MULTILINE)


def worker_heartbeat(port: int) -> float:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=4) as response:
        found = _HEARTBEAT.findall(response.read().decode())
    if not found:
        raise ValueError("no heartbeat reported yet")
    return max(float(value) for value in found)


def check(kind: str) -> str | None:
    """None when healthy, otherwise what is wrong."""
    try:
        if kind == "worker":
            last = worker_heartbeat(int(os.environ["WORKER_METRICS_PORT"]))
        else:
            last = BEAT_FILE.stat().st_mtime
    except (OSError, ValueError, KeyError) as exc:
        return f"{type(exc).__name__}: {exc}"
    age = time.time() - last
    return f"last sign of life {age:.0f} s ago" if age > MAX_AGE_SECONDS else None


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in ("worker", "scheduler"):
        print("usage: python -m workers.healthcheck <worker|scheduler>", file=sys.stderr)
        return 64
    problem = check(argv[0])
    print(problem or "healthy")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

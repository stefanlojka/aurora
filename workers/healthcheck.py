"""Container health check for the workers (docker-compose.yml).

    python -m workers.healthcheck worker      # its own metrics endpoint shows a recent heartbeat

Exits 0 when healthy, 1 otherwise. Only the standard library is used: this runs every few
seconds, and importing the worker's code each time would cost more CPU than some workers use
when idle.

A worker's metrics endpoint starts once its code is imported and its processes are started
(workers/runner.py), so a worker that can't import its code never becomes healthy. Afterwards
the heartbeat shows that the main process runs; it doesn't show that a stage or a scheduled job
can finish (the queue and stuck-run alerts do).
"""

from __future__ import annotations

import os
import re
import sys
import time
import urllib.request

# The same limit as the AuroraWorkerHeartbeatStale alert. Workers report every 15 s.
MAX_AGE_SECONDS = 120

_HEARTBEAT = re.compile(r"^aurora_worker_last_heartbeat_timestamp\{[^}]*\} (\S+)$", re.MULTILINE)


def worker_heartbeat(port: int) -> float:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=4) as response:
        found = _HEARTBEAT.findall(response.read().decode())
    if not found:
        raise ValueError("no heartbeat reported yet")
    return max(float(value) for value in found)


def check() -> str | None:
    """None when healthy, otherwise what is wrong."""
    try:
        last = worker_heartbeat(int(os.environ["WORKER_METRICS_PORT"]))
    except (OSError, ValueError, KeyError) as exc:
        return f"{type(exc).__name__}: {exc}"
    age = time.time() - last
    return f"last sign of life {age:.0f} s ago" if age > MAX_AGE_SECONDS else None


def main(argv: list[str]) -> int:
    if argv != ["worker"]:
        print("usage: python -m workers.healthcheck worker", file=sys.stderr)
        return 64
    problem = check()
    print(problem or "healthy")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

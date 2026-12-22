"""Jobs for tests/unit/test_runner.py, run by workers/runner.py in its child processes.

The work is files in $RUNNER_TEST_DIR: `todo-<n>` holds what to do, a child takes it by renaming
it to `taken-<n>`, and writes `<outcome>-<n>` with its process id.
"""

from __future__ import annotations

import os
import signal
import time
from pathlib import Path

# Imported here and not in the work: on a busy machine the import alone can take the rest of the
# soft limit. The runner has set the metrics directory before it loads this module.
from app.core import metrics
from workers.runner import Job, StageTimeLimit


def _dir() -> Path:
    return Path(os.environ["RUNNER_TEST_DIR"])


def take() -> str | None:
    for todo in sorted(_dir().glob("todo-*")):
        name = todo.name.removeprefix("todo-")
        try:
            todo.rename(_dir() / f"taken-{name}")
        except FileNotFoundError:  # another child took it
            continue
        return name
    return None


def _record(outcome: str, name: str) -> None:
    (_dir() / f"{outcome}-{name}").write_text(str(os.getpid()))


def run(name: str) -> None:
    what = (_dir() / f"taken-{name}").read_text().split()
    if what[0] == "crash":
        os._exit(3)
    if what[0] == "hang":  # doesn't react to the soft limit
        signal.signal(signal.SIGALRM, signal.SIG_IGN)
        time.sleep(60)
    if what[0] == "sleep":
        try:
            time.sleep(float(what[1]))
        except StageTimeLimit:
            _record("timeout", name)
            return
    metrics.OCR_PAGES.labels(method="test").inc()
    _record("done", name)


JOB = Job(service="runner-test", processes=2, soft_limit=1.0, hard_limit=2.0, take=take, run=run,
          poll_seconds=0.2)

"""Run a worker: a parent process and child processes that take stages from the queue.

    python -m workers.runner ocr
    python -m workers.runner inference
    python -m workers.runner maintenance
    python -m workers.runner suggestions

It replaces Celery's prefork pool and beat (docs/architecture.md) and keeps what the
workers relied on there (ADR 0002):

- **One stage per child process at a time.** A crash or heap corruption in a native library
  (PDFium, Tesseract) ends one child, and the parent starts another.
- **Time limits.** The soft limit raises `StageTimeLimit` inside the work, which fails the
  attempt as retryable. A child still busy `TASK_KILL_GRACE_SECONDS` later is killed and
  replaced; the stage's lease then lapses, and the reconciler puts it back in the queue.
- **A stop finishes the work in hand.** On SIGTERM each child finishes its stage and takes no
  new one. Docker kills what is left after its stop timeout.
- **Metrics from all processes** on the parent's endpoint (prometheus_client's multiprocess
  mode), with the parent's heartbeat.

Children are started with `spawn`, not `fork`: the parent runs threads (the metrics endpoint,
the heartbeat), and forking a process that has threads can deadlock. A child that replaces
another therefore imports the code afresh, which takes a second or two.

Only the standard library is imported here at first: the metrics directory must be set before
prometheus_client is imported.
"""

from __future__ import annotations

import importlib
import logging
import multiprocessing
import os
import shutil
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field

JOBS = {"ocr": "workers.ocr.tasks:JOB", "inference": "workers.inference.tasks:JOB",
        "maintenance": "workers.maintenance.tasks:JOB",
        "suggestions": "workers.suggestions.tasks:JOB"}
METRICS_DIR = "/tmp/aurora-metrics"  # noqa: S108 - the container's own tmpfs
TICK_SECONDS = 0.5
# A child that ends this soon after its start is replaced only after a pause, so that one that
# can't start (the database is down, the code doesn't import) doesn't restart in a tight loop.
SHORT_LIFE_SECONDS = 10.0
RESTART_PAUSE_SECONDS = 2.0
STOP_CHECK_SECONDS = 1.0

log = logging.getLogger("aurora.worker.runner")


class StageTimeLimit(BaseException):
    """The work in hand reached its soft time limit. Inherits from BaseException so inner
    `except Exception:` blocks cannot swallow or misclassify it. Retryable
    (workers.common.classify_error)."""


def _sleep(seconds: float) -> bool:
    time.sleep(seconds)
    return False


@dataclass(frozen=True)
class Job:
    """What a worker's children do. Each child imports it from the job's module."""

    service: str
    processes: int
    soft_limit: float
    hard_limit: float
    # The next unit of work, or None when there is none.
    take: Callable[[], object | None]
    run: Callable[[object], object]
    # How long to wait at most when there was nothing to take.
    poll_seconds: float = 5.0
    # Runs once in each child. Returns how to wait for new work: a function that returns True
    # as soon as there may be some, or False after the time given.
    start: Callable[[], Callable[[float], bool]] = field(default=lambda: _sleep)


def load(ref: str) -> Job:
    module, _, name = ref.partition(":")
    job = getattr(importlib.import_module(module), name)
    if not isinstance(job, Job):
        raise TypeError(f"{ref} is not a Job")
    return job


# --- child ----------------------------------------------------------------------------------

def _child(ref: str, busy_until, parent: int) -> None:  # busy_until: a shared double
    stopping = False

    def stop(*_args) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the parent decides
    job = load(ref)

    def soft_limit(*_args) -> None:
        raise StageTimeLimit(f"soft time limit of {job.soft_limit:g} s reached")

    signal.signal(signal.SIGALRM, soft_limit)
    wait = job.start()

    def idle() -> None:
        """Until there may be work, a poll is due, or the child should stop."""
        deadline = time.monotonic() + job.poll_seconds
        while not stopping and os.getppid() == parent:
            left = deadline - time.monotonic()
            if left <= 0 or wait(min(left, STOP_CHECK_SECONDS)):
                return

    while not stopping and os.getppid() == parent:
        try:
            work = job.take()
        except Exception:
            log.warning("taking work failed; trying again", exc_info=True)
            work = None
        if work is None:
            idle()
            continue
        # Monotonic: the same clock in every process, and no clock change moves it.
        busy_until.value = time.monotonic() + job.hard_limit
        try:
            signal.setitimer(signal.ITIMER_REAL, job.soft_limit)
            try:
                job.run(work)
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
        except StageTimeLimit:
            # Reached outside the stage's own error handling (e.g. while storing the result):
            # the stage's lease lapses, and the reconciler puts it back in the queue.
            log.warning("soft time limit reached after the work", extra={"service": job.service})
        except Exception:
            log.exception("work ended with an error", extra={"service": job.service})
        finally:
            busy_until.value = 0.0


# --- parent ---------------------------------------------------------------------------------

class _Slot:
    def __init__(self, context, ref: str) -> None:
        self.context = context
        self.ref = ref
        self.busy_until = context.Value("d", 0.0, lock=False)
        self.process = None
        self.started = 0.0
        self.not_before = 0.0

    def start(self) -> None:
        self.busy_until.value = 0.0
        self.process = self.context.Process(target=_child, args=(self.ref, self.busy_until, os.getpid()),
                                            daemon=False)
        self.process.start()
        self.started = time.monotonic()
        log.info("worker process started", extra={"pid": self.process.pid})

    def ended(self) -> None:
        """Forget the ended process and decide when to replace it."""
        pid = self.process.pid
        if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
            from prometheus_client import multiprocess

            multiprocess.mark_process_dead(pid)
        lived = time.monotonic() - self.started
        self.not_before = time.monotonic() + (RESTART_PAUSE_SECONDS if lived < SHORT_LIFE_SECONDS else 0)
        self.process = None


def _check(slot: _Slot) -> None:
    if slot.process is None:
        if time.monotonic() >= slot.not_before:
            slot.start()
        return
    if not slot.process.is_alive():
        slot.process.join()
        log.warning("worker process ended; starting another",
                    extra={"pid": slot.process.pid, "exit_code": slot.process.exitcode})
        slot.ended()
        return
    if _kill_if_overdue(slot):
        slot.ended()


def _kill_if_overdue(slot: _Slot) -> bool:
    busy_until = slot.busy_until.value
    if not busy_until or time.monotonic() <= busy_until:
        return False
    log.error("worker process killed at its hard time limit", extra={"pid": slot.process.pid})
    slot.process.kill()
    slot.process.join()
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not (argv[0] in JOBS or ":" in argv[0]):
        print(f"usage: python -m workers.runner <{'|'.join(JOBS)}>", file=sys.stderr)
        return 64
    ref = JOBS.get(argv[0], argv[0])

    # Counters are incremented in the children. The directory is emptied at every start, so a
    # previous run's files don't count.
    metrics_dir = os.environ.setdefault("PROMETHEUS_MULTIPROC_DIR", METRICS_DIR)
    shutil.rmtree(metrics_dir, ignore_errors=True)
    os.makedirs(metrics_dir)

    job = load(ref)
    from app.core.config import get_settings
    from app.core.logging import configure_logging

    configure_logging(job.service, get_settings().log_level)
    stopping = False

    def stop(signum, _frame) -> None:
        nonlocal stopping
        stopping = True
        log.info("stopping: the work in hand is finished first", extra={"signal": signum})

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    context = multiprocessing.get_context("spawn")
    slots = [_Slot(context, ref) for _ in range(job.processes)]
    for slot in slots:
        slot.start()
    from workers.common import setup_worker

    setup_worker(job.service)
    log.info("worker started", extra={"processes": job.processes, "soft_limit_s": job.soft_limit,
                                      "hard_limit_s": job.hard_limit})
    while not stopping:
        for slot in slots:
            _check(slot)
        time.sleep(TICK_SECONDS)

    running = [slot for slot in slots if slot.process is not None and slot.process.is_alive()]
    for slot in running:
        slot.process.terminate()  # SIGTERM: finish the work in hand
    while running := [slot for slot in running if slot.process.is_alive() and not _kill_if_overdue(slot)]:
        time.sleep(0.1)
    log.info("worker stopped")
    return 0


if __name__ == "__main__":
    # Through the module's own name, so that the children (which `spawn` starts from it) and
    # workers.common share one StageTimeLimit, not this copy run as __main__.
    from workers.runner import main as run

    sys.exit(run(sys.argv[1:]))

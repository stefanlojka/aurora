"""Periodic maintenance: put stuck stages back in the queue, apply the retention period, and delete
the files of replaced runs and of failed uploads.

Run by workers/runner.py (`python -m workers.runner maintenance`). Its processes take due jobs
from the timetable in the database (app/core/schedule.py), so the schedule needs no process of its
own. The storage user of this worker may list and delete, but not read or write, documents.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from app.core import schedule
from app.core.config import TASK_KILL_GRACE_SECONDS, get_settings
from app.core.logging import configure_logging
from app.core.schedule import DailyAt, Every
from app.core.storage import get_storage
from app.documents import uploads
from app.workflows import processing, retention
from workers.common import classify_error, new_session
from workers.runner import Job, StageTimeLimit

SERVICE = "aurora-worker-maintenance"
log = logging.getLogger("aurora.worker.maintenance")

# The longest any job may run. Each document is its own transaction: a purge stopped here
# resumes on the next run.
TIME_LIMIT_SECONDS = 1800


def reconcile() -> dict:
    session = new_session()
    try:
        return processing.reconcile(session, get_settings())
    finally:
        session.close()


def purge_expired() -> dict:
    return retention.purge_expired(new_session, get_storage(), get_settings().retention_days).as_dict()


def remove_old_run_files() -> dict:
    days = get_settings().old_run_files_days
    return retention.remove_old_run_files(new_session, get_storage(), days).as_dict()


def remove_abandoned_uploads() -> dict:
    return uploads.remove_abandoned_uploads(new_session, get_storage()).as_dict()


# name -> (when, what). Retention (AURORA_RETENTION_DAYS) runs here because this is the only
# service whose storage user may delete objects without uploading them.
TIMETABLE: dict[str, tuple[schedule.Schedule, Callable[[], dict]]] = {
    "reconcile": (Every(60), reconcile),
    "purge_expired": (DailyAt(3, 0), purge_expired),
    # Page images of replaced runs (AURORA_OLD_RUN_FILES_DAYS) and leftovers of deleted documents.
    "remove_old_run_files": (DailyAt(3, 30), remove_old_run_files),
    # Files of uploads that failed before their document was saved.
    "remove_abandoned_uploads": (DailyAt(3, 45), remove_abandoned_uploads),
}
SCHEDULES = {name: when for name, (when, _) in TIMETABLE.items()}

_ensured = False


def take() -> str | None:
    """A due job, which no other process will run; None when none is due."""
    global _ensured
    session = new_session()
    try:
        if not _ensured:
            schedule.ensure(session, SCHEDULES)
            _ensured = True
        return schedule.claim_due(session, SCHEDULES)
    finally:
        session.close()


def run(name: str) -> str:
    started = time.perf_counter()
    try:
        result = TIMETABLE[name][1]()
    except (Exception, StageTimeLimit) as exc:
        log.exception("scheduled job failed", extra={"job": name})
        outcome, error = "failed", classify_error(exc)[1]
    else:
        log.info("scheduled job finished",
                 extra={"job": name, "result": result,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1)})
        outcome, error = "succeeded", None
        # What one item's failure left undone. The reconciler's own `failed` counts documents that
        # used up their attempts, which is its work, so it counts its failures as `errors`.
        if undone := result.get("errors", result.get("failed", 0)):
            outcome, error = "failed", f"{undone} item(s) failed; the log says why"
    session = new_session()
    try:
        schedule.record_end(session, name, outcome, error)
    finally:
        session.close()
    return outcome


def _start() -> Callable[[float], bool]:
    configure_logging(SERVICE, get_settings().log_level)

    def wait(seconds: float) -> bool:
        time.sleep(seconds)
        return False

    return wait


# Two processes, so the reconciler isn't held up by a long purge.
JOB = Job(service=SERVICE, processes=2, soft_limit=TIME_LIMIT_SECONDS,
          hard_limit=TIME_LIMIT_SECONDS + TASK_KILL_GRACE_SECONDS, take=take, run=run,
          poll_seconds=get_settings().queue_poll_seconds, start=_start)

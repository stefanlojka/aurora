"""Periodic maintenance, run by the maintenance worker on the `maintenance` queue:
recover lost messages and expired worker leases, apply the retention period, and delete
the files of replaced runs and of failed uploads."""

from __future__ import annotations

from app.core.config import TASK_KILL_GRACE_SECONDS, get_settings
from app.core.queue import (
    TASK_PURGE_EXPIRED,
    TASK_RECONCILE,
    TASK_REMOVE_ABANDONED_UPLOADS,
    TASK_REMOVE_OLD_RUN_FILES,
    CeleryDispatcher,
    get_celery,
)
from app.core.storage import get_storage
from app.documents import uploads
from app.workflows import processing, retention
from workers.common import new_session

celery = get_celery()

# Under the broker's visibility timeout (1 h), so a slow purge isn't delivered twice.
# Each document is its own transaction: a purge stopped here resumes on the next run.
PURGE_TIME_LIMIT_SECONDS = 1800


@celery.task(name=TASK_RECONCILE)
def reconcile() -> dict:
    session = new_session()
    try:
        return processing.reconcile(session, CeleryDispatcher(), get_settings())
    finally:
        session.close()


@celery.task(name=TASK_PURGE_EXPIRED, soft_time_limit=PURGE_TIME_LIMIT_SECONDS,
             time_limit=PURGE_TIME_LIMIT_SECONDS + TASK_KILL_GRACE_SECONDS)
def purge_expired() -> dict:
    return retention.purge_expired(
        new_session, get_storage(), get_settings().retention_days).as_dict()


@celery.task(name=TASK_REMOVE_OLD_RUN_FILES, soft_time_limit=PURGE_TIME_LIMIT_SECONDS,
             time_limit=PURGE_TIME_LIMIT_SECONDS + TASK_KILL_GRACE_SECONDS)
def remove_old_run_files() -> dict:
    return retention.remove_old_run_files(
        new_session, get_storage(), get_settings().old_run_files_days).as_dict()


@celery.task(name=TASK_REMOVE_ABANDONED_UPLOADS, soft_time_limit=PURGE_TIME_LIMIT_SECONDS,
             time_limit=PURGE_TIME_LIMIT_SECONDS + TASK_KILL_GRACE_SECONDS)
def remove_abandoned_uploads() -> dict:
    return uploads.remove_abandoned_uploads(new_session, get_storage()).as_dict()

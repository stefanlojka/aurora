"""Periodic maintenance, run by the maintenance worker on the `maintenance` queue:
recover lost messages and expired worker leases, and apply the retention period."""

from __future__ import annotations

from app.core.config import TASK_KILL_GRACE_SECONDS, get_settings
from app.core.queue import TASK_PURGE_EXPIRED, TASK_RECONCILE, CeleryDispatcher, get_celery
from app.core.storage import get_storage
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

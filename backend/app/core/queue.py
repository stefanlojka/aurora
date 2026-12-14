"""Task queue configuration and dispatch.

The business application dispatches work *by task name* so that it never imports
worker code (an import-linter contract enforces this). Each worker type consumes
its own queue and can be scaled and deployed independently.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Protocol

from celery import Celery
from celery.schedules import crontab
from kombu import Queue

from app.core.config import get_settings

log = logging.getLogger(__name__)

QUEUE_OCR = "ocr"
QUEUE_INFERENCE = "inference"
QUEUE_MAINTENANCE = "maintenance"

TASK_OCR = "aurora.ocr.run"
TASK_INFERENCE = "aurora.inference.run"
TASK_RECONCILE = "aurora.maintenance.reconcile"
TASK_PURGE_EXPIRED = "aurora.maintenance.purge_expired"
TASK_REMOVE_OLD_RUN_FILES = "aurora.maintenance.remove_old_run_files"
TASK_REMOVE_ABANDONED_UPLOADS = "aurora.maintenance.remove_abandoned_uploads"

TASK_ROUTES = {
    TASK_OCR: {"queue": QUEUE_OCR},
    TASK_INFERENCE: {"queue": QUEUE_INFERENCE},
    TASK_RECONCILE: {"queue": QUEUE_MAINTENANCE},
    TASK_PURGE_EXPIRED: {"queue": QUEUE_MAINTENANCE},
    TASK_REMOVE_OLD_RUN_FILES: {"queue": QUEUE_MAINTENANCE},
    TASK_REMOVE_ABANDONED_UPLOADS: {"queue": QUEUE_MAINTENANCE},
}


@lru_cache
def get_celery() -> Celery:
    settings = get_settings()
    celery = Celery("aurora", broker=settings.redis_url)
    celery.conf.update(
        task_queues=[Queue(QUEUE_OCR), Queue(QUEUE_INFERENCE), Queue(QUEUE_MAINTENANCE)],
        task_routes=TASK_ROUTES,
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        # At-least-once delivery: acknowledge only after the handler finished so a
        # crashed worker's message is redelivered. Handlers are idempotent.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_transport_options={
            "visibility_timeout": 3600,
            # Where a worker keeps the messages it is working on. Each service has its own place,
            # so that its Redis user can't reach another's (docker-compose.yml).
            "unacked_key": f"{settings.service_name}.unacked",
            "unacked_index_key": f"{settings.service_name}.unacked_index",
            "unacked_mutex_key": f"{settings.service_name}.unacked_mutex",
        },
        # Celery's remote control obeys anyone who can sign in to Redis: it can stop workers, or
        # make them stop taking work while they still look healthy. AURORA doesn't use it.
        # workers/start-prefork.sh switches off the status messages between workers too.
        worker_enable_remote_control=False,
        # No results are stored. With an expiry, beat would send a daily cleanup job to a queue
        # that no worker reads.
        result_expires=None,
        timezone="UTC",
        beat_schedule={
            "reconcile-stuck-runs": {"task": TASK_RECONCILE, "schedule": 60.0},
            # Retention (AURORA_RETENTION_DAYS). Runs on the maintenance worker, the only
            # service whose storage user may delete objects without uploading them.
            "purge-expired-documents": {
                "task": TASK_PURGE_EXPIRED,
                "schedule": crontab(hour=3, minute=0),
                # A run missed by more than a day is skipped: the next one catches up.
                "options": {"expires": 23 * 3600},
            },
            # Page images of replaced runs (AURORA_OLD_RUN_FILES_DAYS) and leftovers of
            # deleted documents.
            "remove-old-run-files": {
                "task": TASK_REMOVE_OLD_RUN_FILES,
                "schedule": crontab(hour=3, minute=30),
                "options": {"expires": 23 * 3600},
            },
            # Files of uploads that failed before their document was saved.
            "remove-abandoned-uploads": {
                "task": TASK_REMOVE_ABANDONED_UPLOADS,
                "schedule": crontab(hour=3, minute=45),
                "options": {"expires": 23 * 3600},
            },
        },
    )
    return celery


class Dispatcher(Protocol):
    def dispatch(self, task_name: str, run_id: str, *, countdown: float | None = None) -> None:
        ...


class CeleryDispatcher:
    def dispatch(self, task_name: str, run_id: str, *, countdown: float | None = None) -> None:
        get_celery().send_task(task_name, args=[run_id], countdown=countdown)
        log.info("job dispatched", extra={"task": task_name, "run_id": run_id})


def queue_depths() -> dict[str, int]:
    """Number of messages waiting in each broker queue (Redis list length)."""
    import redis

    client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
    return {q: int(client.llen(q)) for q in (QUEUE_OCR, QUEUE_INFERENCE, QUEUE_MAINTENANCE)}


def ping_broker() -> bool:
    import redis

    try:
        return bool(redis.Redis.from_url(get_settings().redis_url, socket_timeout=2).ping())
    except redis.RedisError:
        return False

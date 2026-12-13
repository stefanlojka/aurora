"""Shared worker plumbing: stage execution protocol, error classification, metrics.

Long-running work (OCR, inference) happens *outside* database transactions; the
processing service is called only to claim the stage, record the result or record
the failure, each in its own short transaction.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import TypeVar

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import setup_logging, worker_process_init, worker_process_shutdown
from prometheus_client import REGISTRY, CollectorRegistry, multiprocess, start_http_server
from sqlalchemy.orm import Session

from app.core import metrics
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.logging import configure_logging
from app.core.queue import CeleryDispatcher
from app.core.storage import StorageError, StorageUnreachable
from app.workflows import processing
from app.workflows.processing import StageTicket

log = logging.getLogger("aurora.worker")
T = TypeVar("T")

_metrics_started = threading.Event()


class PermanentError(Exception):
    """The input cannot be processed; retrying will not help."""


class RetryableError(Exception):
    """A transient dependency problem; the stage will be retried (bounded)."""


def install_logging(service: str) -> None:
    """Use AURORA's JSON logging in a Celery process (worker or beat).

    Connecting to `setup_logging` makes Celery skip its own logging configuration,
    so its records (task received/succeeded, beat schedule) are JSON as well.
    """

    @setup_logging.connect(weak=False)
    def _configure(**_kwargs) -> None:
        configure_logging(service, get_settings().log_level)


def install_prefork_hooks() -> None:
    """Make a prefork worker safe: per-child resources and process-wide metrics.

    The pool forks children from the parent. A database engine or S3 client created
    before the fork must not be shared with them, and counters incremented in a child
    are only visible to the parent's metrics endpoint through prometheus_client's
    multiprocess mode (enabled by PROMETHEUS_MULTIPROC_DIR, see workers/start-prefork.sh).
    """

    @worker_process_init.connect(weak=False)
    def _child_started(**_kwargs) -> None:
        reset_inherited_resources()

    @worker_process_shutdown.connect(weak=False)
    def _child_stopped(pid=None, **_kwargs) -> None:
        if os.environ.get("PROMETHEUS_MULTIPROC_DIR") and pid:
            multiprocess.mark_process_dead(pid)


def reset_inherited_resources() -> None:
    """Forget connection pools and clients inherited from the parent process."""
    from app.core import db, storage

    if db.get_engine.cache_info().currsize:
        # close=False: the connections belong to the parent; only drop our references.
        db.get_engine().dispose(close=False)
    for cached in (db.get_engine, db.get_session_factory, storage.get_storage):
        cached.cache_clear()


def metrics_registry() -> CollectorRegistry:
    """Registry the worker's metrics endpoint serves.

    In multiprocess mode the parent aggregates the files written by its children.
    """
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return registry
    return REGISTRY


def setup_worker(service: str) -> None:
    port = os.environ.get("WORKER_METRICS_PORT")
    if port and not _metrics_started.is_set():
        start_http_server(int(port), registry=metrics_registry())
        _metrics_started.set()
        log.info("worker metrics endpoint started", extra={"port": int(port)})
    metrics.WORKER_HEARTBEAT.labels(worker=service).set_to_current_time()
    threading.Thread(target=_heartbeat, args=(service,), daemon=True, name="heartbeat").start()


def _heartbeat(service: str, interval: float = 15.0) -> None:
    """Liveness signal for dashboards/alerts, independent of task traffic."""
    while True:
        metrics.WORKER_HEARTBEAT.labels(worker=service).set_to_current_time()
        time.sleep(interval)


def classify_error(exc: BaseException) -> tuple[bool, str]:
    """Return (retryable, safe_message). Messages never contain document content."""
    retryable_attr = getattr(exc, "retryable", None)
    if isinstance(retryable_attr, bool):
        return retryable_attr, str(exc)[:500]
    if isinstance(exc, PermanentError):
        return False, str(exc)[:500]
    if isinstance(exc, RetryableError | StorageError | SoftTimeLimitExceeded | TimeoutError |
                  ConnectionError):
        return True, f"{type(exc).__name__}: {str(exc)[:300]}"
    # Unknown errors are retried; retries are bounded so this cannot loop forever.
    return True, f"unexpected {type(exc).__name__}"


def new_session() -> Session:
    return get_session_factory()()


class LeaseRenewer(threading.Thread):
    """Keeps the stage lease alive while a (possibly long) attempt is running.

    If the worker process dies, renewal stops and the reconciler recovers the
    stage once the lease expires. If renewal reports that this attempt was
    fenced off, the eventual result will be discarded by `complete_*`.
    """

    def __init__(self, ticket: StageTicket, interval_s: float, max_runtime_s: float) -> None:
        super().__init__(daemon=True, name=f"lease-{ticket.run_id}")
        self.ticket = ticket
        self.interval_s = interval_s
        self.deadline = time.monotonic() + max_runtime_s
        self._stopped = threading.Event()

    def run(self) -> None:
        settings = get_settings()
        while not self._stopped.wait(self.interval_s):
            if time.monotonic() >= self.deadline:
                log.error("stage attempt exceeded its maximum runtime; letting the lease lapse",
                          extra={"run_id": str(self.ticket.run_id), "stage": self.ticket.stage,
                                 "attempt": self.ticket.attempt})
                return
            session = new_session()
            try:
                if not processing.renew_lease(session, self.ticket, settings):
                    log.warning("lease lost; result of this attempt will be discarded",
                                extra={"run_id": str(self.ticket.run_id), "stage": self.ticket.stage})
                    return
            except Exception:
                log.warning("lease renewal failed", extra={"run_id": str(self.ticket.run_id)})
            finally:
                session.close()

    def stop(self) -> None:
        self._stopped.set()


def run_stage(
    run_id: str,
    stage: str,
    task_name: str,
    work: Callable[[StageTicket], T],
    complete: Callable[[Session, StageTicket, T], bool],
    service: str,
) -> str:
    settings = get_settings()
    metrics.WORKER_HEARTBEAT.labels(worker=service).set_to_current_time()
    session = new_session()
    try:
        ticket = processing.begin_stage(session, uuid.UUID(run_id), stage, settings)
    finally:
        session.close()
    if ticket is None:
        return "skipped"

    started = time.perf_counter()
    log.info("stage started", extra={"stage": stage, "run_id": run_id, "attempt": ticket.attempt})
    renewer = LeaseRenewer(ticket, settings.stage_lease_seconds / 3, settings.stage_max_runtime_seconds)
    renewer.start()
    try:
        output = work(ticket)
    except Exception as exc:
        retryable, message = classify_error(exc)
        log.warning(
            "stage attempt failed",
            extra={"stage": stage, "run_id": run_id, "attempt": ticket.attempt,
                   "retryable": retryable, "error": message},
            exc_info=not isinstance(exc, PermanentError | RetryableError),
        )
        renewer.stop()
        wait = settings.storage_outage_wait_minutes
        session = new_session()
        try:
            delay = processing.fail_stage(
                session, ticket, message, retryable=retryable,
                outage_wait=timedelta(minutes=wait)
                if wait and isinstance(exc, StorageUnreachable) else None,
            )
        finally:
            session.close()
        if delay is not None:
            processing.safe_dispatch(CeleryDispatcher(), task_name, ticket.run_id, countdown=delay)
            return "retry_scheduled"
        return "failed"

    renewer.stop()
    session = new_session()
    try:
        ok = complete(session, ticket, output)
    finally:
        session.close()
    log.info(
        "stage completed",
        extra={"stage": stage, "run_id": run_id, "attempt": ticket.attempt,
               "duration_ms": round((time.perf_counter() - started) * 1000, 1),
               "committed": ok},
    )
    return "succeeded" if ok else "stale"

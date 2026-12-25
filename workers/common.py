"""Shared worker plumbing: stage execution protocol, error classification, metrics.

Long-running work (OCR, inference) happens *outside* database transactions; the
processing service is called only to claim the stage, record the result or record
the failure, each in its own short transaction. `stage_job` describes such a worker
for workers/runner.py.
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from typing import TypeVar

import psycopg
from prometheus_client import start_http_server
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from app.core import metrics
from app.core.config import TASK_KILL_GRACE_SECONDS, get_settings
from app.core.db import get_session_factory
from app.core.errors import InvalidState
from app.core.logging import configure_logging
from app.core.storage import StorageError, StorageUnreachable
from app.workflows import processing
from app.workflows.processing import StageTicket
from app.workflows.processing.stages import STAGE_CHANNEL
from workers.runner import Job, StageTimeLimit

log = logging.getLogger("aurora.worker")
T = TypeVar("T")

_metrics_started = threading.Event()


class PermanentError(Exception):
    """The input cannot be processed; retrying will not help."""


class RetryableError(Exception):
    """A transient dependency problem; the stage will be retried (bounded)."""


def setup_worker(service: str) -> None:
    port = os.environ.get("WORKER_METRICS_PORT")
    if port and not _metrics_started.is_set():
        start_http_server(int(port), registry=metrics.registry())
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
    if isinstance(exc, RetryableError | StorageError | StageTimeLimit | TimeoutError |
                  ConnectionError):
        return True, f"{type(exc).__name__}: {str(exc)[:300]}"
    if isinstance(exc, InvalidState | DataError):
        # Storing the same result again would fail the same way. A DataError's text holds the
        # value, so only its kind is kept.
        return False, str(exc)[:500] if isinstance(exc, InvalidState) else "the result can't be stored"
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


class Notifications:
    """Waits for a queue's NOTIFY (app.workflows.processing.enqueue, for example) on a connection of its own.

    If the connection can't be made or drops, it waits the time given and says nothing came: the
    worker then looks in the queue as it does after every poll interval.
    """

    def __init__(self, channel: str) -> None:
        self.channel = STAGE_CHANNEL.get(channel, channel)  # a stage's name, or a channel
        self.url = make_url(get_settings().database_url).set(drivername="postgresql").render_as_string(
            hide_password=False)
        self.connection: psycopg.Connection | None = None

    def wait(self, seconds: float) -> bool:
        try:
            if self.connection is None or self.connection.closed:
                self.connection = psycopg.connect(self.url, autocommit=True, connect_timeout=5)
                self.connection.execute(f"LISTEN {self.channel}")  # a fixed name, never user input
            heard = any(True for _ in self.connection.notifies(timeout=seconds, stop_after=1))
            if heard:  # one look in the queue answers all that came so far
                # An encrypted connection hands over one notification at a time, so ask until none is left.
                while any(True for _ in self.connection.notifies(timeout=0)):
                    pass
            return heard
        except psycopg.Error as exc:
            log.warning("can't listen for new work; looking in the queue instead",
                        extra={"channel": self.channel, "error": type(exc).__name__})
            if self.connection is not None:
                with contextlib.suppress(psycopg.Error):
                    self.connection.close()
            self.connection = None
            time.sleep(seconds)
            return False


def claim(stage: str) -> StageTicket | None:
    session = new_session()
    try:
        return processing.claim_next(session, stage, get_settings())
    finally:
        session.close()


def stage_job(
    stage: str,
    service: str,
    work: Callable[[StageTicket], T],
    complete: Callable[[Session, StageTicket, T], bool],
    *,
    soft_limit: float,
    processes: int,
) -> Job:
    """A worker that takes `stage` from the queue and runs it under `soft_limit`."""

    def start() -> Callable[[float], bool]:
        configure_logging(service, get_settings().log_level)
        return Notifications(stage).wait

    return Job(
        service=service,
        processes=processes,
        soft_limit=soft_limit,
        hard_limit=soft_limit + TASK_KILL_GRACE_SECONDS,
        take=lambda: claim(stage),
        run=lambda ticket: run_stage(ticket, work, complete, service),
        poll_seconds=get_settings().queue_poll_seconds,
        start=start,
    )


def run_stage(
    ticket: StageTicket,
    work: Callable[[StageTicket], T],
    complete: Callable[[Session, StageTicket, T], bool],
    service: str,
) -> str:
    """Run one claimed attempt: the work, then its result or its failure."""
    settings = get_settings()
    metrics.WORKER_HEARTBEAT.labels(worker=service).set_to_current_time()
    stage, run_id = ticket.stage, str(ticket.run_id)
    started = time.perf_counter()
    log.info("stage started", extra={"stage": stage, "run_id": run_id, "attempt": ticket.attempt})
    renewer = LeaseRenewer(ticket, settings.stage_lease_seconds / 3, settings.stage_max_runtime_seconds)
    renewer.start()
    try:
        try:
            output = work(ticket)
        finally:
            renewer.stop()
            renewer.join(timeout=1.0)
        session = new_session()
        try:
            ok = complete(session, ticket, output)
        finally:
            session.close()
    except (Exception, StageTimeLimit) as exc:
        retryable, message = classify_error(exc)
        log.warning(
            "stage attempt failed",
            extra={"stage": stage, "run_id": run_id, "attempt": ticket.attempt,
                   "retryable": retryable, "error": message},
            exc_info=not isinstance(exc, PermanentError | RetryableError),
        )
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
        return "failed" if delay is None else "retry_scheduled"

    log.info(
        "stage completed",
        extra={"stage": stage, "run_id": run_id, "attempt": ticket.attempt,
               "duration_ms": round((time.perf_counter() - started) * 1000, 1),
               "committed": ok},
    )
    return "succeeded" if ok else "stale"

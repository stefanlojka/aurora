"""The stage protocol the workers use: claim, lease, finish, fail and retry (see the package)."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import SYSTEM
from app.core import metrics
from app.core.config import Settings
from app.core.db import utcnow
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.workflows import states
from app.workflows.models import ProcessingRun, StageExecution

log = logging.getLogger(__name__)

STAGES = ("ocr", "inference")
STAGE_RUNNING_STATUS = {"ocr": S.OCR_RUNNING, "inference": S.INFERENCE_RUNNING}
STAGE_RETRY_STATUS = {"ocr": S.QUEUED, "inference": S.OCR_COMPLETED}
# Workers LISTEN here. A notification carries nothing: it only says to look in the table.
STAGE_CHANNEL = {"ocr": "aurora_ocr", "inference": "aurora_inference"}


@dataclass(frozen=True)
class StageTicket:
    run_id: uuid.UUID
    document_id: uuid.UUID
    stage: str
    attempt: int
    max_attempts: int


def enqueue(session: Session, row: StageExecution, delay: float = 0.0) -> None:
    """Make a pending stage ready for a worker, in the caller's transaction.

    Postgres delivers the notification only when that transaction commits, so a stage is never
    announced before it can be seen, and never made ready without being announced. Delayed
    retries are picked up on the next poll once `available_at` passes.
    """
    row.available_at = utcnow() + timedelta(seconds=delay)
    if delay <= 0:
        session.execute(select(func.pg_notify(STAGE_CHANNEL[row.stage], "")))


def claim_next(session: Session, stage: str, settings: Settings) -> StageTicket | None:
    """Take the stage that has been ready longest, or None when none is.

    `SKIP LOCKED` passes over the stages other workers are taking at the same moment. A stage
    that must not run any more (its document was deleted, its run replaced) is passed over and
    taken out of the queue.
    """
    while True:
        row = session.scalar(
            select(StageExecution)
            .where(StageExecution.stage == stage, StageExecution.status == "pending",
                   StageExecution.available_at <= utcnow())
            .order_by(StageExecution.available_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            session.rollback()
            return None
        ticket, skipped = _start(session, row, settings)
        if ticket is not None:
            return ticket
        if skipped:
            row.available_at = None
            session.commit()
        # Otherwise its run failed for good (committed): look for the next one.


def ready_counts(session: Session) -> dict[str, int]:
    """Stages a worker could take now, per stage (the backlog, for the metrics)."""
    counts = dict(session.execute(
        select(StageExecution.stage, func.count())
        .where(StageExecution.status == "pending", StageExecution.available_at <= utcnow())
        .group_by(StageExecution.stage)).all())
    return {stage: counts.get(stage, 0) for stage in STAGES}


def _lock_stage(session: Session, run_id: uuid.UUID, stage: str) -> StageExecution | None:
    return session.scalar(
        select(StageExecution)
        .where(StageExecution.run_id == run_id, StageExecution.stage == stage)
        .with_for_update()
    )


def _skip(stage: str, reason: str, run_id: uuid.UUID) -> None:
    metrics.STAGE_OUTCOMES.labels(stage=stage, outcome="duplicate_skipped").inc()
    log.info("stage skipped", extra={"stage": stage, "run_id": str(run_id), "reason": reason})


def begin_stage(
    session: Session, run_id: uuid.UUID, stage: str, settings: Settings
) -> StageTicket | None:
    """Claim a stage for execution, or return None if this delivery must be skipped."""
    row = _lock_stage(session, run_id, stage)
    if row is None:
        _skip(stage, "unknown_run", run_id)
        session.rollback()
        return None
    ticket, skipped = _start(session, row, settings)
    if skipped:
        session.rollback()
    return ticket


def _start(session: Session, row: StageExecution, settings: Settings) -> tuple[StageTicket | None, bool]:
    """Start an attempt on a locked stage row. Returns the ticket, or None and whether the stage
    was skipped (then nothing is committed) rather than failed for good (committed)."""
    run_id, stage = row.run_id, row.stage
    run = session.get(ProcessingRun, run_id)
    document = session.get(Document, run.document_id, with_for_update=True)
    now = utcnow()
    reason = None
    if document is None or document.deleted_at is not None:
        reason = "document_deleted"
    elif run.status in {"superseded", "failed", "succeeded"} or document.current_run_id != run.id:
        reason = f"run_{run.status}"
    elif row.status in {"succeeded", "failed"}:
        reason = f"stage_{row.status}"
    elif row.status == "running" and row.locked_until and row.locked_until > now:
        reason = "leased_by_other_worker"
    elif stage == "inference":
        ocr = session.scalar(
            select(StageExecution).where(
                StageExecution.run_id == run_id, StageExecution.stage == "ocr"
            )
        )
        if ocr is None or ocr.status != "succeeded":
            reason = "prerequisite_not_met"
    if reason:
        _skip(stage, reason, run_id)
        return None, True

    if row.attempts >= row.max_attempts:
        # A lease expired after the final attempt (e.g. worker crash): give up.
        fail_run(session, row, run, document, "lease expired after final attempt")
        session.commit()
        return None, False

    row.attempts += 1
    row.status = "running"
    row.available_at = None
    row.locked_until = now + timedelta(seconds=settings.stage_lease_seconds)
    row.started_at = now
    run.status = "running"
    states.transition(
        session,
        document,
        STAGE_RUNNING_STATUS[stage],
        SYSTEM,
        details={"run_id": str(run.id), "attempt": row.attempts},
    )
    session.commit()
    return StageTicket(run.id, document.id, stage, row.attempts, row.max_attempts), False


def renew_lease(session: Session, ticket: StageTicket, settings: Settings) -> bool:
    """Extend the lease of a running attempt (worker heartbeat).

    Fenced by attempt number: returns False if this attempt no longer owns the
    stage (lease expired and the stage was put back in the queue), so the caller can stop.
    """
    result = session.execute(
        update(StageExecution)
        .where(
            StageExecution.run_id == ticket.run_id,
            StageExecution.stage == ticket.stage,
            StageExecution.status == "running",
            StageExecution.attempts == ticket.attempt,
        )
        .values(locked_until=utcnow() + timedelta(seconds=settings.stage_lease_seconds))
    )
    session.commit()
    return result.rowcount == 1


def fenced_stage(
    session: Session, ticket: StageTicket, *, also_lock: str | None = None
) -> StageExecution | None:
    """The locked stage, or None when this attempt's result must not be stored: another attempt
    took over, the run was superseded, or the document was deleted meanwhile.

    Locks `StageExecution` rows in deterministic stage order before locking `Document`, matching
    `reconcile` and `_start` so concurrent transactions cannot AB-BA deadlock.
    """
    if also_lock is not None:
        locked = list(
            session.scalars(
                select(StageExecution)
                .where(
                    StageExecution.run_id == ticket.run_id,
                    StageExecution.stage.in_([ticket.stage, also_lock]),
                )
                .order_by(StageExecution.stage)
                .with_for_update()
            )
        )
        row = next((s for s in locked if s.stage == ticket.stage), None)
    else:
        row = _lock_stage(session, ticket.run_id, ticket.stage)
    document = session.get(Document, ticket.document_id, with_for_update=True, populate_existing=True)
    if (row is None or row.status != "running" or row.attempts != ticket.attempt
            or document is None or document.deleted_at is not None
            or document.current_run_id != ticket.run_id):
        log.warning(
            "stale stage result discarded",
            extra={"run_id": str(ticket.run_id), "stage": ticket.stage, "attempt": ticket.attempt},
        )
        session.rollback()
        return None
    return row


def finish_stage(row: StageExecution, engine: str | None) -> None:
    now = utcnow()
    row.status = "succeeded"
    row.waiting_since = None
    row.engine = engine
    row.finished_at = now
    row.locked_until = None
    row.duration_ms = int((now - row.started_at).total_seconds() * 1000) if row.started_at else None
    metrics.STAGE_OUTCOMES.labels(stage=row.stage, outcome="succeeded").inc()
    if row.duration_ms is not None:
        metrics.STAGE_DURATION.labels(stage=row.stage).observe(row.duration_ms / 1000)


def fail_run(
    session: Session,
    row: StageExecution,
    run: ProcessingRun,
    document: Document,
    error: str,
) -> None:
    row.status = "failed"
    row.finished_at = utcnow()
    row.locked_until = None
    row.available_at = None
    row.last_error = error[:2000]
    # Mark downstream pending stages of this run terminal so dead `pending` rows do not accumulate.
    session.execute(
        update(StageExecution)
        .where(
            StageExecution.run_id == run.id,
            StageExecution.id != row.id,
            StageExecution.status == "pending",
        )
        .values(status="cancelled", available_at=None, locked_until=None)
    )
    run.status = "failed"
    run.error = error[:2000]
    run.finished_at = utcnow()
    metrics.STAGE_OUTCOMES.labels(stage=row.stage, outcome="failed").inc()
    states.transition(
        session,
        document,
        S.FAILED,
        SYSTEM,
        reason=f"{row.stage} failed after {row.attempts} attempt(s): {error}"[:500],
        details={"run_id": str(run.id), "stage": row.stage},
    )


def fail_stage(
    session: Session,
    ticket: StageTicket,
    error: str,
    *,
    retryable: bool,
    outage_wait: timedelta | None = None,
) -> float | None:
    """Record a failed attempt. Returns a retry delay in seconds, or None if terminal.

    `outage_wait` is set when object storage couldn't be reached: the stage then keeps trying
    for that long, and fails if the outage lasts longer.
    """
    row = fenced_stage(session, ticket)
    if row is None:
        return None
    run = session.get(ProcessingRun, ticket.run_id)
    document = session.get(Document, ticket.document_id, with_for_update=True)
    row.last_error = error[:2000]
    if outage_wait is None:
        row.waiting_since = None
    else:
        row.waiting_since = row.waiting_since or utcnow()
        if utcnow() - row.waiting_since < outage_wait:
            # One more attempt instead of not counting this one: `attempts` is the fencing token.
            row.max_attempts += 1
        else:
            retryable = False
            error = f"storage unreachable for over {outage_wait}: {error}"
    if retryable and row.attempts < row.max_attempts:
        row.status = "pending"
        row.locked_until = None
        delay = float(min(300, 5 * 2 ** min(row.attempts - 1, 10)))
        enqueue(session, row, delay)
        states.transition(session, document, STAGE_RETRY_STATUS[row.stage], SYSTEM,
                          reason="waiting for storage" if outage_wait else "retry scheduled")
        audit.record(
            session,
            SYSTEM,
            "stage.retry_scheduled",
            "document",
            document.id,
            details={
                "run_id": str(run.id),
                "stage": row.stage,
                "attempt": row.attempts,
                "max_attempts": row.max_attempts,
                "delay_s": delay,
                "error": error[:300],
            },
        )
        metrics.STAGE_OUTCOMES.labels(stage=row.stage, outcome="retry").inc()
        session.commit()
        return delay
    fail_run(session, row, run, document, error)
    session.commit()
    return None

"""Recover stages whose worker died, and stages left out of the queue."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session, aliased

from app.audit.service import SYSTEM
from app.core.config import Settings
from app.core.db import utcnow
from app.documents.models import Document
from app.workflows import states
from app.workflows.models import ProcessingRun, StageExecution
from app.workflows.processing.stages import STAGE_RETRY_STATUS, enqueue, fail_run

log = logging.getLogger(__name__)

Recovery = Callable[[Session, StageExecution, ProcessingRun, Document], str | None]


def reconcile(session: Session, settings: Settings) -> dict[str, int]:
    """Put stages whose worker died back in the queue, or fail them after their last attempt.

    Safe to run concurrently with workers: it only makes stages ready; `claim_next`
    decides under a lock whether the work is actually executed.

    Each stage is its own transaction, so one that can't be recovered doesn't stop the others.
    """
    now = utcnow()
    expired = [StageExecution.status == "running", StageExecution.locked_until < now]
    ocr_stage = aliased(StageExecution)
    ocr_done = exists(
        select(1).where(
            ocr_stage.run_id == StageExecution.run_id,
            ocr_stage.stage == "ocr",
            ocr_stage.status == "succeeded",
        )
    )
    left_out = [
        StageExecution.status == "pending",
        StageExecution.available_at.is_(None),
        StageExecution.updated_at < now - timedelta(minutes=settings.stuck_run_minutes),
        or_(StageExecution.stage != "inference", ocr_done),
    ]
    counts = {"expired_leases": 0, "stale_pending": 0, "failed": 0, "errors": 0}
    for conditions, recover in ((expired, _end_attempt), (left_out, _queue_again)):
        ids = session.scalars(
            select(StageExecution.id)
            .join(ProcessingRun, ProcessingRun.id == StageExecution.run_id)
            .where(*conditions, ProcessingRun.status.in_(["queued", "running"]))
        ).all()
        session.rollback()
        for stage_id in ids:
            try:
                if outcome := _recover(session, stage_id, conditions, recover):
                    counts[outcome] += 1
            except Exception:
                session.rollback()
                counts["errors"] += 1
                log.exception("recovering a stage failed", extra={"stage_id": str(stage_id)})

    if any(counts.values()):
        log.info("reconciliation completed", extra=counts)
    return counts


def _recover(session: Session, stage_id: uuid.UUID, conditions: list, recover: Recovery) -> str | None:
    """Locks the stage, then its document, as the workers do: a deletion holds the document while
    it changes the runs, so any other order could lock the two up."""
    row = session.scalar(
        select(StageExecution).where(StageExecution.id == stage_id, *conditions)
        .with_for_update(skip_locked=True).execution_options(populate_existing=True)
    )
    if row is None:  # a worker has it, or had it meanwhile
        session.rollback()
        return None
    run = session.get(ProcessingRun, row.run_id)
    document = session.get(Document, run.document_id, with_for_update=True, populate_existing=True)
    if document.deleted_at is not None or document.current_run_id != run.id:
        session.rollback()
        return None
    outcome = recover(session, row, run, document)
    session.commit()
    return outcome


def _end_attempt(session: Session, row: StageExecution, run: ProcessingRun, document: Document) -> str:
    if row.attempts >= row.max_attempts:
        fail_run(session, row, run, document, "worker lease expired after final attempt")
        return "failed"
    row.status = "pending"
    row.locked_until = None
    row.waiting_since = None
    enqueue(session, row)
    states.transition(session, document, STAGE_RETRY_STATUS[row.stage], SYSTEM, reason="worker lease expired")
    return "expired_leases"


def _queue_again(
    session: Session, row: StageExecution, run: ProcessingRun, document: Document
) -> str | None:
    """A pending stage left out of the queue, e.g. by an older version or by hand."""
    if row.stage == "inference" and session.scalar(
        select(StageExecution.status).where(
            StageExecution.run_id == row.run_id, StageExecution.stage == "ocr")
    ) != "succeeded":
        return None
    enqueue(session, row)
    row.updated_at = utcnow()
    return "stale_pending"

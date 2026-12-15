"""Recover stages whose worker died, and stages left out of the queue."""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import SYSTEM
from app.core.config import Settings
from app.core.db import utcnow
from app.documents.models import Document
from app.workflows import states
from app.workflows.models import ProcessingRun, StageExecution
from app.workflows.processing.stages import STAGE_RETRY_STATUS, enqueue, fail_run

log = logging.getLogger(__name__)


def reconcile(session: Session, settings: Settings) -> dict[str, int]:
    """Put stages whose worker died back in the queue, or fail them after their last attempt.

    Safe to run concurrently with workers: it only makes stages ready; `claim_next`
    decides under a lock whether the work is actually executed.
    """
    now = utcnow()
    stale_before = now - timedelta(minutes=settings.stuck_run_minutes)
    counts = {"expired_leases": 0, "stale_pending": 0, "failed": 0}

    expired = session.scalars(
        select(StageExecution)
        .join(ProcessingRun, ProcessingRun.id == StageExecution.run_id)
        .where(
            StageExecution.status == "running",
            StageExecution.locked_until < now,
            ProcessingRun.status.in_(["queued", "running"]),
        )
        .with_for_update(skip_locked=True)
    ).all()
    for row in expired:
        run = session.get(ProcessingRun, row.run_id)
        document = session.get(Document, run.document_id)
        if row.attempts >= row.max_attempts:
            fail_run(session, row, run, document, "worker lease expired after final attempt")
            counts["failed"] += 1
        else:
            row.status = "pending"
            row.locked_until = None
            row.waiting_since = None
            enqueue(session, row)
            states.transition(session, document, STAGE_RETRY_STATUS[row.stage], SYSTEM,
                              reason="worker lease expired")
            counts["expired_leases"] += 1

    pending = session.scalars(
        select(StageExecution)
        .join(ProcessingRun, ProcessingRun.id == StageExecution.run_id)
        .where(
            StageExecution.status == "pending",
            StageExecution.available_at.is_(None),
            StageExecution.updated_at < stale_before,
            ProcessingRun.status.in_(["queued", "running"]),
        )
        .with_for_update(skip_locked=True)
    ).all()
    for row in pending:
        if row.stage == "inference":
            ocr = session.scalar(
                select(StageExecution).where(
                    StageExecution.run_id == row.run_id, StageExecution.stage == "ocr"
                )
            )
            if ocr is None or ocr.status != "succeeded":
                continue
        enqueue(session, row)  # left out of the queue, e.g. by an older version or by hand
        row.updated_at = now
        counts["stale_pending"] += 1

    session.commit()
    if any(counts.values()):
        log.info("reconciliation completed", extra=counts)
    return counts

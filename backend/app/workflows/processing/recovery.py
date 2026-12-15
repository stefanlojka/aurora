"""Recover runs whose messages were lost or whose worker died."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import SYSTEM
from app.core.config import Settings
from app.core.db import utcnow
from app.core.queue import Dispatcher
from app.documents.models import Document
from app.workflows import states
from app.workflows.models import ProcessingRun, StageExecution
from app.workflows.processing.stages import STAGE_RETRY_STATUS, STAGE_TASK, enqueue, fail_run, safe_dispatch

log = logging.getLogger(__name__)


def reconcile(session: Session, dispatcher: Dispatcher, settings: Settings) -> dict[str, int]:
    """Recover runs whose messages were lost or whose worker died.

    Safe to run concurrently with workers: it only re-dispatches; `begin_stage`
    decides under a lock whether the work is actually executed.
    """
    now = utcnow()
    stale_before = now - timedelta(minutes=settings.stuck_run_minutes)
    redispatch: list[tuple[str, uuid.UUID]] = []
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
            redispatch.append((STAGE_TASK[row.stage], row.run_id))
            counts["expired_leases"] += 1

    pending = session.scalars(
        select(StageExecution)
        .join(ProcessingRun, ProcessingRun.id == StageExecution.run_id)
        .where(
            StageExecution.status == "pending",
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
        if row.available_at is None:
            enqueue(session, row)  # a stage left out of the queue, e.g. by an older version
        row.updated_at = now
        redispatch.append((STAGE_TASK[row.stage], row.run_id))
        counts["stale_pending"] += 1

    session.commit()
    for task, run_id in redispatch:
        safe_dispatch(dispatcher, task, run_id)
    if any(counts.values()):
        log.info("reconciliation completed", extra=counts)
    return counts

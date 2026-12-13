"""Processing-pipeline orchestration.

Reliability model (see ADR 0002):

* Runs consist of stages (ocr, inference). Each stage row is the unit of
  idempotency and retry accounting.
* Workers call `begin_stage` which takes a *lease* under a row lock. Duplicate
  deliveries of a message for a stage that is finished, failed or leased by
  another worker are skipped.
* Each attempt increments `attempts`, which also acts as a fencing token: a
  worker whose lease expired (e.g. it hung) cannot commit results after another
  worker has taken over, because its attempt number no longer matches.
* Results are written by deleting and re-inserting run-scoped rows in a single
  transaction, so repeating a stage never duplicates data.
* Retries are bounded (`max_attempts`) with exponential backoff; exhaustion
  moves the document to FAILED with a recorded reason (dead-letter state).
* Messages are dispatched after commit. A lost message or crashed worker is
  recovered by `reconcile`, which runs periodically.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import SYSTEM, Actor
from app.core import metrics
from app.core.config import Settings
from app.core.db import utcnow
from app.core.errors import AuroraError, InvalidState
from app.core.queue import TASK_INFERENCE, TASK_OCR, Dispatcher
from app.core.storage import ObjectStorage
from app.documents import access
from app.documents import service as documents
from app.documents.file_validation import validate_upload
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.identity.policy import Permission, Principal
from app.workflows import states, validation
from app.workflows.contracts import InferenceOutput, OcrOutput
from app.workflows.models import (
    ApprovedResult,
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    ReviewDecision,
    StageExecution,
    ValidationResult,
)
from app.workflows.routing import route
from app.workflows.schemas import fields_for

log = logging.getLogger(__name__)

STAGES = ("ocr", "inference")
STAGE_TASK = {"ocr": TASK_OCR, "inference": TASK_INFERENCE}
STAGE_RUNNING_STATUS = {"ocr": S.OCR_RUNNING, "inference": S.INFERENCE_RUNNING}
STAGE_RETRY_STATUS = {"ocr": S.QUEUED, "inference": S.OCR_COMPLETED}


@dataclass(frozen=True)
class StageTicket:
    run_id: uuid.UUID
    document_id: uuid.UUID
    stage: str
    attempt: int
    max_attempts: int


# ---------------------------------------------------------------------------
# Submission
# ---------------------------------------------------------------------------


def safe_dispatch(dispatcher: Dispatcher, task: str, run_id: uuid.UUID, countdown=None) -> bool:
    """Dispatch after commit. Failure is tolerated: the reconciler re-dispatches."""
    try:
        dispatcher.dispatch(task, str(run_id), countdown=countdown)
        return True
    except Exception:  # broker unavailable
        log.warning("dispatch failed, will be recovered by reconciler", extra={"run_id": str(run_id)})
        return False


def submit_document(
    session: Session,
    storage: ObjectStorage,
    dispatcher: Dispatcher,
    settings: Settings,
    principal: Principal,
    data: bytes,
    filename: str | None,
    *,
    access_group: str | None,
    source: str,
) -> tuple[Document, ProcessingRun]:
    access.require(principal, Permission.DOCUMENT_UPLOAD)
    group = documents.resolve_access_group(principal, access_group)
    try:
        validated = validate_upload(
            data,
            filename,
            max_bytes=settings.max_upload_bytes,
            max_pdf_pages=settings.max_pdf_pages,
            max_image_pixels=settings.max_image_pixels,
        )
    except AuroraError as exc:
        reason = str(exc.details.get("reason", exc.code))
        metrics.UPLOADS_REJECTED.labels(reason=reason).inc()
        audit.record(
            session,
            principal.actor,
            "document.upload",
            "document",
            None,
            outcome="rejected",
            details={"reason": reason, "message": exc.message, "size_bytes": len(data)},
        )
        session.commit()
        raise
    document = documents.create_document(
        session, storage, principal, validated, data, access_group=group, source=source
    )
    run = start_run(session, document, "upload", principal.actor, settings)
    session.commit()
    metrics.DOCUMENTS_UPLOADED.labels(content_type=validated.content_type).inc()
    safe_dispatch(dispatcher, TASK_OCR, run.id)
    return document, run


def start_run(
    session: Session, document: Document, trigger: str, actor: Actor, settings: Settings
) -> ProcessingRun:
    if document.current_run_id:
        previous = session.get(ProcessingRun, document.current_run_id)
        if previous and previous.status in {"queued", "running"}:
            previous.status = "superseded"
            previous.finished_at = utcnow()
    number = (
        session.scalar(
            select(func.max(ProcessingRun.run_number)).where(
                ProcessingRun.document_id == document.id
            )
        )
        or 0
    ) + 1
    run = ProcessingRun(document_id=document.id, run_number=number, trigger=trigger)
    session.add(run)
    session.flush()
    for stage in STAGES:
        session.add(
            StageExecution(run_id=run.id, stage=stage, max_attempts=settings.stage_max_attempts)
        )
    document.current_run_id = run.id
    states.transition(
        session, document, S.QUEUED, actor, details={"run_id": str(run.id), "trigger": trigger}
    )
    return run


def reprocess(
    session: Session,
    dispatcher: Dispatcher,
    settings: Settings,
    principal: Principal,
    document_id: uuid.UUID,
) -> ProcessingRun:
    document = access.get_document_for(
        session, principal, document_id, Permission.DOCUMENT_REPROCESS, for_update=True
    )
    if S(document.status) not in states.REPROCESSABLE:
        raise InvalidState(f"Documents in status {document.status} cannot be reprocessed")
    run = start_run(session, document, "reprocess", principal.actor, settings)
    session.commit()
    safe_dispatch(dispatcher, TASK_OCR, run.id)
    return run


# ---------------------------------------------------------------------------
# Stage protocol used by the workers
# ---------------------------------------------------------------------------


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
        session.rollback()
        return None

    if row.attempts >= row.max_attempts:
        # A lease expired after the final attempt (e.g. worker crash): give up.
        _fail(session, row, run, document, "lease expired after final attempt")
        session.commit()
        return None

    row.attempts += 1
    row.status = "running"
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
    return StageTicket(run.id, document.id, stage, row.attempts, row.max_attempts)


def renew_lease(session: Session, ticket: StageTicket, settings: Settings) -> bool:
    """Extend the lease of a running attempt (worker heartbeat).

    Fenced by attempt number: returns False if this attempt no longer owns the
    stage (lease expired and the work was re-dispatched), so the caller can stop.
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


def _fenced_stage(session: Session, ticket: StageTicket) -> StageExecution | None:
    row = _lock_stage(session, ticket.run_id, ticket.stage)
    if row is None or row.status != "running" or row.attempts != ticket.attempt:
        log.warning(
            "stale stage result discarded",
            extra={"run_id": str(ticket.run_id), "stage": ticket.stage, "attempt": ticket.attempt},
        )
        session.rollback()
        return None
    return row


def _finish(row: StageExecution, engine: str | None) -> None:
    now = utcnow()
    row.status = "succeeded"
    row.engine = engine
    row.finished_at = now
    row.locked_until = None
    row.duration_ms = int((now - row.started_at).total_seconds() * 1000) if row.started_at else None
    metrics.STAGE_OUTCOMES.labels(stage=row.stage, outcome="succeeded").inc()
    if row.duration_ms is not None:
        metrics.STAGE_DURATION.labels(stage=row.stage).observe(row.duration_ms / 1000)


def complete_ocr(
    session: Session, dispatcher: Dispatcher, ticket: StageTicket, output: OcrOutput
) -> bool:
    row = _fenced_stage(session, ticket)
    if row is None:
        return False
    document = session.get(Document, ticket.document_id, with_for_update=True)
    session.execute(delete(DocumentPage).where(DocumentPage.run_id == ticket.run_id))
    for page in output.pages:
        session.add(
            DocumentPage(
                run_id=ticket.run_id,
                document_id=ticket.document_id,
                page_number=page.page_number,
                text=page.text,
                method=page.method,
                ocr_confidence=page.ocr_confidence,
                width=page.width,
                height=page.height,
                image_key=page.image_key,
            )
        )
    _finish(row, output.engine)
    document.page_count = len(output.pages)
    confidences = [p.ocr_confidence for p in output.pages if p.ocr_confidence is not None]
    states.transition(session, document, S.OCR_COMPLETED, SYSTEM)
    audit.record(
        session,
        SYSTEM,
        "ocr.completed",
        "document",
        document.id,
        details={
            "run_id": str(ticket.run_id),
            "engine": output.engine,
            "pages": len(output.pages),
            "methods": sorted({p.method for p in output.pages}),
            "mean_ocr_confidence": round(sum(confidences) / len(confidences), 3)
            if confidences
            else None,
            "artifact_key": output.artifact_key,
        },
    )
    session.commit()
    safe_dispatch(dispatcher, TASK_INFERENCE, ticket.run_id)
    return True


def complete_inference(
    session: Session, settings: Settings, ticket: StageTicket, output: InferenceOutput
) -> bool:
    row = _fenced_stage(session, ticket)
    if row is None:
        return False
    run = session.get(ProcessingRun, ticket.run_id)
    document = session.get(Document, ticket.document_id, with_for_update=True)
    for model in (ClassificationPrediction, ExtractedField):
        session.execute(delete(model).where(model.run_id == ticket.run_id))
    session.execute(delete(ValidationResult).where(ValidationResult.run_id == ticket.run_id))

    cls = output.classification
    cls_threshold = settings.classification_threshold_override or cls.threshold
    fld_threshold = settings.field_threshold_override or output.field_threshold
    by_name = {f.name: f for f in output.fields}
    specs = fields_for(cls.label)
    values = {spec.name: by_name[spec.name].value if spec.name in by_name else None for spec in specs}
    outcomes = validation.validate(cls.label, values)
    routing = route(
        cls, output.fields, outcomes, classification_threshold=cls_threshold,
        field_threshold=fld_threshold,
    )

    session.add(
        ClassificationPrediction(
            run_id=run.id,
            document_id=document.id,
            model_name=cls.model_name,
            model_version=cls.model_version,
            model_version_id=uuid.UUID(cls.model_version_id) if cls.model_version_id else None,
            dataset_version=cls.dataset_version,
            label=cls.label,
            confidence=cls.confidence,
            probabilities=cls.probabilities,
            threshold=cls_threshold,
            latency_ms=cls.latency_ms,
        )
    )
    for spec in specs:
        out = by_name.get(spec.name)
        session.add(
            ExtractedField(
                run_id=run.id,
                document_id=document.id,
                name=spec.name,
                data_type=spec.data_type,
                required=spec.required,
                raw_value=out.raw_value if out else None,
                value=out.value if out else None,
                confidence=out.confidence if out else None,
                threshold=fld_threshold,
                page_number=out.page_number if out else None,
                span_start=out.span_start if out else None,
                span_end=out.span_end if out else None,
                bboxes=[b.model_dump() for b in out.bboxes] if out else [],
                extractor_version=output.extractor_version,
                review_reasons=routing.field_reasons.get(spec.name, []),
            )
        )
    for o in outcomes:
        session.add(
            ValidationResult(
                run_id=run.id,
                phase="prediction",
                rule_id=o.rule_id,
                ruleset_version=validation.RULESET_VERSION,
                field_name=o.field_name,
                severity=o.severity,
                passed=o.passed,
                message=o.message,
            )
        )
    _finish(row, f"{cls.model_name}:{cls.model_version}+{output.extractor_version}")
    run.status = "succeeded"
    run.finished_at = utcnow()
    run.routing = routing.as_dict()

    metrics.PREDICTIONS.labels(model=cls.model_name, version=cls.model_version, label=cls.label).inc()
    metrics.ROUTING.labels(
        decision="review_required" if routing.review_required else "straight_through"
    ).inc()
    audit.record(
        session,
        SYSTEM,
        "prediction.recorded",
        "document",
        document.id,
        details={
            "run_id": str(run.id),
            "model": cls.model_name,
            "model_version": cls.model_version,
            "dataset_version": cls.dataset_version,
            "label": cls.label,
            "confidence": round(cls.confidence, 4),
            "extractor_version": output.extractor_version,
        },
    )
    failed = [o for o in outcomes if not o.passed]
    audit.record(
        session,
        SYSTEM,
        "validation.completed",
        "document",
        document.id,
        details={
            "ruleset_version": validation.RULESET_VERSION,
            "errors": sum(1 for o in failed if o.severity == "error"),
            "warnings": sum(1 for o in failed if o.severity == "warning"),
        },
    )
    audit.record(
        session,
        SYSTEM,
        "routing.decided",
        "document",
        document.id,
        details={
            "decision": routing.as_dict()["decision"],
            "document_reasons": [r["code"] for r in routing.document_reasons],
            "fields_flagged": sorted(routing.field_reasons),
        },
    )

    if not routing.review_required and settings.auto_approve_straight_through:
        from app.workflows import review  # local import: review depends on this module

        session.flush()  # approval reads this run's prediction and fields back
        states.transition(session, document, S.IN_REVIEW, SYSTEM)
        review.approve_internal(session, document, run, SYSTEM, mode="auto")
    else:
        states.transition(session, document, S.IN_REVIEW, SYSTEM)
    session.commit()
    return True


def _fail(
    session: Session,
    row: StageExecution,
    run: ProcessingRun,
    document: Document,
    error: str,
) -> None:
    row.status = "failed"
    row.finished_at = utcnow()
    row.locked_until = None
    row.last_error = error[:2000]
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
    session: Session, ticket: StageTicket, error: str, *, retryable: bool
) -> float | None:
    """Record a failed attempt. Returns a retry delay in seconds, or None if terminal."""
    row = _fenced_stage(session, ticket)
    if row is None:
        return None
    run = session.get(ProcessingRun, ticket.run_id)
    document = session.get(Document, ticket.document_id, with_for_update=True)
    row.last_error = error[:2000]
    if retryable and row.attempts < row.max_attempts:
        row.status = "pending"
        row.locked_until = None
        delay = float(min(300, 5 * 2 ** (row.attempts - 1)))
        states.transition(session, document, STAGE_RETRY_STATUS[row.stage], SYSTEM,
                          reason="retry scheduled")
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
    _fail(session, row, run, document, error)
    session.commit()
    return None


# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------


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
            _fail(session, row, run, document, "worker lease expired after final attempt")
            counts["failed"] += 1
        else:
            row.status = "pending"
            row.locked_until = None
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
        row.updated_at = now
        redispatch.append((STAGE_TASK[row.stage], row.run_id))
        counts["stale_pending"] += 1

    session.commit()
    for task, run_id in redispatch:
        safe_dispatch(dispatcher, task, run_id)
    if any(counts.values()):
        log.info("reconciliation completed", extra=counts)
    return counts


# ---------------------------------------------------------------------------
# Deletion
# ---------------------------------------------------------------------------


def delete_document(
    session: Session,
    storage: ObjectStorage,
    principal_or_actor: Principal | Actor,
    document_id: uuid.UUID,
    reason: str,
) -> dict[str, int]:
    """Delete a document's originals, derived artifacts and personal data.

    The audit trail is kept (it contains no document content); review decisions
    are retained for accountability but their values are redacted.
    """
    if isinstance(principal_or_actor, Principal):
        document = access.get_document_for(
            session, principal_or_actor, document_id, Permission.DOCUMENT_DELETE, for_update=True
        )
        actor = principal_or_actor.actor
    else:
        document = session.get(Document, document_id, with_for_update=True)
        actor = principal_or_actor
    for model in (DocumentPage, ExtractedField, ClassificationPrediction, ApprovedResult):
        session.execute(delete(model).where(model.document_id == document.id))
    for decision in session.scalars(
        select(ReviewDecision).where(ReviewDecision.document_id == document.id)
    ):
        decision.before = {"redacted": True} if decision.before else None
        decision.after = {"redacted": True} if decision.after else None
        decision.comment = None
    for run in session.scalars(select(ProcessingRun).where(ProcessingRun.document_id == document.id)):
        if run.status in {"queued", "running"}:
            run.status = "superseded"
    removed = documents.purge_document(session, storage, actor, document, reason)
    session.commit()
    return removed

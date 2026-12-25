"""Accept a document and start its processing run."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core import metrics
from app.core.config import Settings
from app.core.errors import AuroraError, InvalidState
from app.core.storage import ObjectStorage
from app.documents import access
from app.documents import service as documents
from app.documents.file_validation import validate_upload
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.identity.policy import Permission, Principal
from app.workflows import states, suggestions
from app.workflows.models import ProcessingRun, StageExecution, TypeReading
from app.workflows.processing.stages import STAGES, enqueue


def submit_document(
    session: Session,
    storage: ObjectStorage,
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
    return document, run


def start_run(
    session: Session, document: Document, trigger: str, actor: Actor, settings: Settings
) -> ProcessingRun:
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
        row = StageExecution(run_id=run.id, stage=stage, max_attempts=settings.stage_max_attempts)
        session.add(row)
        if stage == STAGES[0]:
            enqueue(session, row)
    document.current_run_id = run.id
    # The type a person or an approval gave it belongs to the earlier run. A published result
    # keeps its own.
    document.document_type = None
    session.execute(delete(TypeReading).where(TypeReading.document_id == document.id))
    suggestions.drop(session, document.id)
    states.transition(
        session, document, S.QUEUED, actor, details={"run_id": str(run.id), "trigger": trigger}
    )
    return run


def reprocess(
    session: Session,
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
    return run

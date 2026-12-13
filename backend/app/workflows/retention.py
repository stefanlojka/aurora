"""Deleting documents: on request, and when they are older than AURORA_RETENTION_DAYS.

`purge_expired` is used by the daily maintenance task (workers/maintenance/tasks.py) and by
`python -m app.cli purge-expired`. Each document is deleted in its own transaction, the
same way as an admin deletion (originals, derived files and personal data go; the audit
trail stays), so a failure leaves the rest to the next run.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit.service import SYSTEM, Actor
from app.core.storage import ObjectStorage
from app.documents import access
from app.documents import service as documents
from app.documents.models import Document
from app.identity.policy import Permission, Principal
from app.workflows.models import (
    ApprovedResult,
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    ReviewDecision,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PurgeResult:
    days: int
    expired: int
    deleted: int
    failed: int

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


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


def purge_expired(
    new_session: Callable[[], Session], storage: ObjectStorage, days: int, *, dry_run: bool = False
) -> PurgeResult:
    """Delete every document created more than `days` days ago; 0 days means off."""
    if days <= 0:
        log.info("retention purge is off", extra={"retention_days": days})
        return PurgeResult(days, 0, 0, 0)
    session = new_session()
    try:
        ids = [d.id for d in documents.expired_documents(session, days)]
    finally:
        session.close()
    if dry_run:
        return PurgeResult(days, len(ids), 0, 0)

    reason = f"retention policy ({days} days)"
    deleted = failed = 0
    for document_id in ids:
        session = new_session()
        try:
            # Lock first: an admin may have deleted it since the list was read.
            document = session.get(Document, document_id, with_for_update=True)
            if document is None or document.deleted_at is not None:
                session.rollback()
                continue
            delete_document(session, storage, SYSTEM, document_id, reason)
            deleted += 1
        except Exception:
            # Objects removed before a failed commit are gone; the next run deletes the
            # rest and records the deletion then.
            session.rollback()
            failed += 1
            log.exception("retention purge failed for a document",
                          extra={"document_id": str(document_id)})
        finally:
            session.close()
    result = PurgeResult(days, len(ids), deleted, failed)
    log.info("retention purge finished", extra=result.as_dict())
    return result

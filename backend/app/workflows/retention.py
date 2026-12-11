"""Retention: delete documents older than AURORA_RETENTION_DAYS.

Used by the daily maintenance task (workers/maintenance/tasks.py) and by
`python -m app.cli purge-expired`. Each document is deleted in its own transaction, the
same way as an admin deletion (originals, derived files and personal data go; the audit
trail stays), so a failure leaves the rest to the next run.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass

from sqlalchemy.orm import Session

from app.audit.service import SYSTEM
from app.core.storage import ObjectStorage
from app.documents import service as documents
from app.documents.models import Document
from app.workflows import pipeline

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PurgeResult:
    days: int
    expired: int
    deleted: int
    failed: int

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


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
            pipeline.delete_document(session, storage, SYSTEM, document_id, reason)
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

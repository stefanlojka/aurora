"""Deleting documents: on request, and when they are older than AURORA_RETENTION_DAYS.
Deleting the files of processing runs that a newer run replaced.

`purge_expired` is used by the daily maintenance task (workers/maintenance/tasks.py) and by
`python -m app.cli purge-expired`. Each document is deleted in its own transaction, the
same way as an admin deletion (originals, derived files and personal data go; the audit
trail stays), so a failure leaves the rest to the next run.

`remove_old_run_files` deletes only page images and OCR files, which can be made again from
the original. A replaced run keeps its records: page text, predictions, fields, decisions.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import timedelta
from itertools import pairwise

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import SYSTEM, Actor
from app.core.db import utcnow
from app.core.storage import ObjectStorage, run_of_key, run_prefix
from app.documents import access
from app.documents import service as documents
from app.documents.models import Document
from app.identity.policy import Permission, Principal
from app.workflows import publishing
from app.workflows.models import (
    ApprovedResult,
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    ReviewDecision,
    SuggestionRequest,
    TypeReading,
    ValidationResult,
)

log = logging.getLogger(__name__)


# What remains of a deleted document's routing.
ROUTING_KEPT = ("decision", "review_required")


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
    *,
    withdrawal: str = "deleted",
) -> dict[str, int]:
    """Delete a document's originals, derived artifacts and personal data.

    The audit trail is kept and contains no document content: the reason is kept on the
    document instead (`deletion_reason`), as typed text can name a person. Review decisions
    are retained for accountability but their values are redacted. Connected systems are
    told that the document's approved result is withdrawn, with `withdrawal` as the reason.
    """
    if isinstance(principal_or_actor, Principal):
        document = access.get_document_for(
            session, principal_or_actor, document_id, Permission.DOCUMENT_DELETE, for_update=True
        )
        actor = principal_or_actor.actor
    else:
        document = session.get(Document, document_id, with_for_update=True)
        actor = principal_or_actor
    for model in (DocumentPage, ExtractedField, TypeReading, SuggestionRequest, ClassificationPrediction,
                  ApprovedResult):
        session.execute(delete(model).where(model.document_id == document.id))
    for decision in session.scalars(
        select(ReviewDecision).where(ReviewDecision.document_id == document.id)
    ):
        decision.before = {"redacted": True} if decision.before else None
        decision.after = {"redacted": True} if decision.after else None
        decision.comment = None
    runs = list(session.scalars(select(ProcessingRun).where(ProcessingRun.document_id == document.id)))
    # Its messages can hold values from the document.
    session.execute(delete(ValidationResult).where(ValidationResult.run_id.in_([run.id for run in runs])))
    for run in runs:
        if run.status in {"queued", "running"}:
            run.status = "superseded"
        run.error = None
        if run.routing:
            # The reasons' messages can too: what a second reading found, for example. The
            # decision stays for the statistics.
            run.routing = {k: run.routing[k] for k in ROUTING_KEPT if k in run.routing}
    removed = documents.purge_document(session, storage, actor, document, reason,
                                       by_retention=withdrawal == "retention")
    # After the slow work in the object storage: this makes other approvals wait.
    publishing.record_withdrawal(session, actor, document.id, withdrawal)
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
            delete_document(session, storage, SYSTEM, document_id, reason, withdrawal="retention")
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


@dataclass(frozen=True)
class OldRunFilesResult:
    days: int
    found: int  # runs whose files aren't needed any more
    cleaned: int
    failed: int
    objects: int
    unknown: int  # runs the database doesn't know: their files are kept

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def remove_old_run_files(
    new_session: Callable[[], Session], storage: ObjectStorage, days: int, *, dry_run: bool = False
) -> OldRunFilesResult:
    """Delete the files of runs replaced more than `days` days ago (0: keep them), and any that a
    worker stored after their document was deleted.

    It starts from the stored files, so it also finds what an interrupted deletion or a late
    worker left. Files the database doesn't know are only counted: after losing the database
    they may be all there is.
    """
    stored: dict[uuid.UUID, set[uuid.UUID]] = {}
    for key in storage.keys(storage.buckets.derived, "documents/"):
        if ids := run_of_key(key):
            stored.setdefault(uuid.UUID(ids[0]), set()).add(uuid.UUID(ids[1]))

    found = cleaned = failed = objects = unknown = 0
    for document_id, run_ids in stored.items():
        session = new_session()
        try:
            reasons = _unneeded_runs(session, document_id, days)
            unknown += len(run_ids - reasons.keys())
            for run_id in run_ids:
                if not (reason := reasons.get(run_id)):
                    continue
                found += 1
                if dry_run:
                    continue
                removed = storage.delete_prefix(
                    storage.buckets.derived, run_prefix(str(document_id), str(run_id)))
                audit.record(session, SYSTEM, "document.run_files_deleted", "document", document_id,
                             details={"run_id": str(run_id), "reason": reason, "objects_removed": removed})
                session.commit()
                cleaned += 1
                objects += removed
        except Exception:
            # The next run deletes the rest.
            session.rollback()
            failed += 1
            log.exception("deleting old run files failed for a document",
                          extra={"document_id": str(document_id)})
        finally:
            session.close()
    result = OldRunFilesResult(days, found, cleaned, failed, objects, unknown)
    log.info("old run files checked" if dry_run else "old run files deleted", extra=result.as_dict())
    return result


def _unneeded_runs(session: Session, document_id: uuid.UUID, days: int) -> dict[uuid.UUID, str | None]:
    """Every run of the document -> why its files can go, or None.

    A run that was replaced never becomes the current one again, so this can't become wrong
    between the check and the deletion.
    """
    document = session.get(Document, document_id)
    if document is None:
        return {}
    runs = list(session.scalars(select(ProcessingRun).where(ProcessingRun.document_id == document_id)
                                .order_by(ProcessingRun.run_number)))
    if document.deleted_at is not None:
        return {run.id: "document deleted" for run in runs}
    # A published result stays while its document is processed and reviewed again (ADR 0007).
    needed = {document.current_run_id, *session.scalars(select(ApprovedResult.run_id).where(
        ApprovedResult.document_id == document_id, ApprovedResult.superseded_at.is_(None)))}
    cutoff = utcnow() - timedelta(days=days)
    reasons: dict[uuid.UUID, str | None] = {run.id: None for run in runs}
    for run, newer in pairwise(runs):
        if days > 0 and run.id not in needed and newer.created_at < cutoff:
            reasons[run.id] = f"replaced by a newer run more than {days} days ago"
    return reasons

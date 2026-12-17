"""Document lifecycle operations: create, read, download, delete/purge."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core.db import new_id, utcnow
from app.core.errors import Conflict, Forbidden, ValidationFailed
from app.core.storage import ObjectStorage, StorageError, derived_prefix, original_key
from app.documents import access
from app.documents.file_validation import ValidatedFile
from app.documents.models import Document, DocumentStatus, PendingUpload
from app.identity.policy import Permission, Principal, is_group_name, normalize_group

log = logging.getLogger(__name__)


class StorageUnavailable(Conflict):
    status_code = 503
    code = "storage_unavailable"


class UploadExpired(Conflict):
    status_code = 503
    code = "upload_expired"


def resolve_access_group(principal: Principal, requested: str | None) -> str:
    if requested:
        requested = normalize_group(requested)
        if not is_group_name(requested):
            raise ValidationFailed("Invalid access group name", group=requested[:64])
        if not principal.can_access_group(requested):
            raise Forbidden("You cannot upload into this access group", group=requested)
        return requested
    if principal.access_groups:
        return principal.access_groups[0]
    if principal.is_admin:
        return "general"
    raise Forbidden("Your account has no access group to upload into")


def find_duplicate(session: Session, access_group: str, sha256: str) -> Document | None:
    return session.scalar(
        select(Document).where(
            Document.access_group == access_group,
            Document.sha256 == sha256,
            Document.deleted_at.is_(None),
        )
    )


def create_document(
    session: Session,
    storage: ObjectStorage,
    principal: Principal,
    validated: ValidatedFile,
    data: bytes,
    *,
    access_group: str,
    source: str,
) -> Document:
    """Store the immutable original and add its metadata record (not yet committed).

    The file is announced and the announcement committed before it is stored, so that a
    failed upload can be cleaned up later. A failure alone doesn't say that the file can go:
    when the connection is lost during the commit, the document may have been saved.
    """
    existing = find_duplicate(session, access_group, validated.sha256)
    if existing:
        audit.record(
            session,
            principal.actor,
            "document.upload",
            "document",
            existing.id,
            outcome="duplicate",
            details={"sha256": validated.sha256},
        )
        session.commit()
        raise Conflict(
            "This document was already uploaded", existing_document_id=str(existing.id)
        )

    document_id = new_id()
    key = original_key(str(document_id), validated.sha256)
    session.add(PendingUpload(document_id=document_id))
    session.commit()
    try:
        storage.put(
            storage.buckets.originals, key, data, validated.content_type, immutable=True
        )
    except StorageError as exc:
        log.error("original upload failed", extra={"document_id": str(document_id)})
        raise StorageUnavailable("Document storage is temporarily unavailable") from exc

    # Removed before the document is added: whoever removes the row decides about the file.
    announced = session.execute(
        delete(PendingUpload).where(PendingUpload.document_id == document_id)
    )
    if announced.rowcount != 1:
        _discard_upload(session, storage, document_id)
        raise UploadExpired("The upload took too long. Please try again")

    document = Document(
        id=document_id,
        filename=validated.filename,
        content_type=validated.content_type,
        size_bytes=validated.size_bytes,
        sha256=validated.sha256,
        storage_key=key,
        page_count=validated.page_count,
        access_group=access_group,
        status=DocumentStatus.RECEIVED.value,
        uploaded_by=principal.id,
        source=source,
    )
    session.add(document)
    try:
        session.flush()
    except IntegrityError as exc:
        # Concurrent upload of the same content won the race.
        _discard_upload(session, storage, document_id)
        raise Conflict("This document was already uploaded") from exc
    audit.record(
        session,
        principal.actor,
        "document.upload",
        "document",
        document.id,
        details={
            # The filename can hold personal data, and audit_events is append-only.
            "content_type": validated.content_type,
            "size_bytes": validated.size_bytes,
            "sha256": validated.sha256,
            "access_group": access_group,
            "source": source,
        },
    )
    return document


def _discard_upload(session: Session, storage: ObjectStorage, document_id: uuid.UUID) -> None:
    """Remove the file of an upload whose document certainly wasn't saved.

    If the storage fails, the announcement stays, if there is one.
    """
    session.rollback()
    try:
        storage.delete_prefix(storage.buckets.originals, derived_prefix(str(document_id)))
    except StorageError:
        log.exception("removing a discarded upload failed", extra={"document_id": str(document_id)})
        return
    session.execute(delete(PendingUpload).where(PendingUpload.document_id == document_id))
    session.commit()


def list_documents(
    session: Session,
    principal: Principal,
    *,
    status: str | None = None,
    document_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Document], int]:
    access.require(principal, Permission.DOCUMENT_READ)
    stmt = access.visible_documents(principal)
    if status:
        stmt = stmt.where(Document.status == status)
    if document_type:
        stmt = stmt.where(Document.document_type == document_type)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(
        stmt.order_by(Document.created_at.desc()).limit(min(limit, 200)).offset(offset)
    )
    return list(rows), total


def read_original(
    session: Session, storage: ObjectStorage, principal: Principal, document_id: uuid.UUID
) -> tuple[Document, bytes]:
    document = access.get_document_for(
        session, principal, document_id, Permission.DOCUMENT_DOWNLOAD
    )
    session.commit()  # gives the connection back: the storage can take long
    try:
        data = storage.get(storage.buckets.originals, document.storage_key)
    except StorageError as exc:
        raise StorageUnavailable("Document storage is temporarily unavailable") from exc
    audit.record(session, principal.actor, "document.download", "document", document.id)
    session.commit()
    return document, data


def purge_document(
    session: Session, storage: ObjectStorage, actor: Actor, document: Document, reason: str,
    *, by_retention: bool = False,
) -> dict[str, int]:
    """Delete the original and all derived artifacts; keep a tombstone and the audit trail.

    Derived database rows (pages with OCR text, predictions, fields) are removed
    by the caller's module (workflows) before this is called. The reason is kept on the
    tombstone, where it can be cleared: the audit trail can't, and typed text can name a person.
    """
    # Delete derived artifacts before the immutable original so a failure on derived leaves the
    # original intact and the transaction rolls back cleanly.
    removed_derived = storage.delete_prefix(
        storage.buckets.derived, derived_prefix(str(document.id))
    )
    removed_originals = storage.delete_prefix(
        storage.buckets.originals, derived_prefix(str(document.id))
    )
    document.deleted_at = utcnow()
    document.filename = "[deleted]"
    document.failure_reason = None
    document.deletion_reason = reason
    audit.record(
        session,
        actor,
        "document.deleted",
        "document",
        document.id,
        details={
            "by": "retention" if by_retention else "request",
            "objects_removed": removed_originals + removed_derived,
        },
    )
    return {"originals": removed_originals, "derived": removed_derived}


def expired_documents(session: Session, retention_days: int) -> list[Document]:
    cutoff = utcnow() - timedelta(days=retention_days)
    return list(
        session.scalars(
            select(Document).where(Document.deleted_at.is_(None), Document.created_at < cutoff)
        )
    )

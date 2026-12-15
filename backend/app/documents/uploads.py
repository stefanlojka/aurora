"""Cleaning up after uploads that stored a file but never saved its document.

An upload announces its file in `pending_uploads` before storing it, and saving the document
removes the announcement in the same transaction (service.create_document). So an old
announcement belongs to a failed upload, and no document ever referred to its file.

`remove_abandoned_uploads` is used by the daily maintenance task (workers/maintenance/tasks.py)
and by `python -m app.cli remove-abandoned-uploads`.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import timedelta
from itertools import batched

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import SYSTEM
from app.core.db import utcnow
from app.core.storage import ObjectStorage, derived_prefix, document_of_key
from app.documents.models import Document, PendingUpload

log = logging.getLogger(__name__)

# The storage client gives up long before. An upload that is still running then, for example
# after the computer slept, finds its announcement gone and saves no document.
ABANDONED_AFTER = timedelta(hours=1)


@dataclass(frozen=True)
class AbandonedUploadsResult:
    found: int
    cleaned: int
    failed: int
    objects: int
    unknown: int  # stored originals with neither a document nor an announcement: they are kept

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def remove_abandoned_uploads(
    new_session: Callable[[], Session], storage: ObjectStorage, *, dry_run: bool = False
) -> AbandonedUploadsResult:
    """Delete the files of uploads announced more than an hour ago, and their announcements.

    Only announced files are deleted. Others that the database doesn't know are counted: after
    losing the database they may be all there is.
    """
    cutoff = utcnow() - ABANDONED_AFTER
    with new_session() as session:
        ids = list(session.scalars(select(PendingUpload.document_id)
                                   .where(PendingUpload.created_at < cutoff)
                                   .order_by(PendingUpload.created_at)))
    cleaned = failed = objects = 0
    for document_id in [] if dry_run else ids:
        with new_session() as session:
            try:
                removed = _remove_upload(session, storage, document_id)
                session.commit()
            except Exception:
                # The announcement is still there, so the next run finishes.
                session.rollback()
                failed += 1
                log.exception("cleaning up a failed upload failed",
                              extra={"document_id": str(document_id)})
                continue
        if removed is not None:
            cleaned += 1
            objects += removed
    with new_session() as session:
        unknown = _unknown_originals(session, storage)
    result = AbandonedUploadsResult(len(ids), cleaned, failed, objects, unknown)
    log.info("abandoned uploads checked" if dry_run else "abandoned uploads removed",
             extra=result.as_dict())
    return result


def _remove_upload(session: Session, storage: ObjectStorage, document_id: uuid.UUID) -> int | None:
    """Files removed, or None if the upload was finished after all. Not yet committed.

    Deleting the announcement comes first, because it also locks it: an upload that is saving
    its document at this moment makes this wait, and the other way round.
    """
    announced = session.execute(delete(PendingUpload).where(PendingUpload.document_id == document_id))
    if announced.rowcount != 1:
        return None
    if session.get(Document, document_id) is not None:
        # Can't happen: both change in one transaction. If it does, the file is the document's.
        log.error("an announced upload has a document; its file is kept",
                  extra={"document_id": str(document_id)})
        return None
    removed = storage.delete_prefix(storage.buckets.originals, derived_prefix(str(document_id)))
    # Not a "document": there never was one to link to.
    audit.record(session, SYSTEM, "upload.abandoned", "upload", document_id,
                 details={"objects_removed": removed})
    return removed


def _unknown_originals(session: Session, storage: ObjectStorage) -> int:
    stored = {uuid.UUID(document_id) for key in storage.keys(storage.buckets.originals, "documents/")
              if (document_id := document_of_key(key))}
    # Announcements first: an upload that finishes in between is then among the documents.
    stored -= set(session.scalars(select(PendingUpload.document_id)))
    return sum(len(ids) - len(session.scalars(select(Document.id).where(Document.id.in_(ids))).all())
               for ids in batched(stored, 1000, strict=False))

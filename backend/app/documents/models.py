from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, new_id, utcnow


class DocumentStatus(enum.StrEnum):
    RECEIVED = "RECEIVED"
    QUEUED = "QUEUED"
    OCR_RUNNING = "OCR_RUNNING"
    OCR_COMPLETED = "OCR_COMPLETED"
    INFERENCE_RUNNING = "INFERENCE_RUNNING"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


TERMINAL_STATUSES = {DocumentStatus.APPROVED, DocumentStatus.REJECTED, DocumentStatus.FAILED}


class Document(TimestampMixin, Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    access_group: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    # Final (human-confirmed) type once reviewed; predicted type lives on the prediction.
    document_type: Mapped[str | None] = mapped_column(String(50))
    current_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", use_alter=True, ondelete="SET NULL")
    )
    failure_reason: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(20), default="ui", nullable=False)  # ui|api
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Kept here, not in the unchangeable audit trail, because the text an admin types can name a
    # person: it can be cleared. The audit event says who deleted the document and when.
    deletion_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_documents_status", "status"),
        Index("ix_documents_access_group", "access_group"),
        Index("ix_documents_created_at", "created_at"),
        # Duplicate detection: the same content may only be active once per group.
        Index(
            "uq_documents_group_sha256_active",
            "access_group",
            "sha256",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class PendingUpload(TimestampMixin, Base):
    """Announces that a file is about to be stored for a document that isn't saved yet.

    Saving the document removes the row in the same transaction, so a stored file always has
    either its document or this row. An old row belongs to an upload that failed.
    """

    __tablename__ = "pending_uploads"

    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)

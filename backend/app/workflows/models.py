from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, new_id, utcnow

PIPELINE_VERSION = "1.0.0"


class ProcessingRun(TimestampMixin, Base):
    """One end-to-end processing attempt of a document (upload or reprocess)."""

    __tablename__ = "processing_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)  # upload|reprocess
    # queued | running | succeeded | failed | superseded (its document was deleted)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    pipeline_version: Mapped[str] = mapped_column(String(20), default=PIPELINE_VERSION)
    routing: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("document_id", "run_number"),)


class StageExecution(Base):
    """Status of one stage within a run; the unit of retries and idempotency."""

    __tablename__ = "stage_executions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    stage: Mapped[str] = mapped_column(String(20), nullable=False)  # ocr|inference
    # pending | running | succeeded | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Object storage has been unreachable since then; unset when it isn't what stops the stage.
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The job queue: a worker may take this pending stage from then on. Unset while the stage
    # isn't ready (inference before its OCR), runs, has ended, or was passed over.
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    engine: Mapped[str | None] = mapped_column(String(100))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("run_id", "stage"),
        Index("ix_stage_status_updated", "status", "updated_at"),
        Index("ix_stage_ready", "stage", "available_at",
              postgresql_where=text("status = 'pending' AND available_at IS NOT NULL")),
        # Leases that ran out (processing.reconcile).
        Index("ix_stage_running_locked", "locked_until", postgresql_where=text("status = 'running'")),
    )


class DocumentPage(Base):
    """OCR/text-extraction output for one page; derived data, scoped to a run."""

    __tablename__ = "document_pages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)  # text_layer|ocr
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    image_key: Mapped[str | None] = mapped_column(String(300))
    # Words whose å, ä, ö or é only a second reading has: {"oberg": "öberg"}. For a warning about a
    # suggested name (ADR 0018). Null on pages without any, or read before migration 0020.
    lost_marks: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('aurora', text)", persisted=True)
    )

    __table_args__ = (
        UniqueConstraint("run_id", "page_number"),
        Index("ix_document_pages_search", "search_vector", postgresql_using="gin"),
        Index("ix_document_pages_document", "document_id"),
    )


class ClassificationPrediction(TimestampMixin, Base):
    __tablename__ = "classification_predictions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("processing_runs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("model_versions.id", ondelete="SET NULL")
    )
    dataset_version: Mapped[str | None] = mapped_column(String(100))
    label: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    probabilities: Mapped[dict] = mapped_column(JSONB, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (Index("ix_classification_predictions_document", "document_id"),)


class ExtractedField(TimestampMixin, Base):
    __tablename__ = "extracted_fields"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    data_type: Mapped[str] = mapped_column(String(20), nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    raw_value: Mapped[str | None] = mapped_column(Text)
    value: Mapped[str | None] = mapped_column(Text)  # normalized predicted value
    confidence: Mapped[float | None] = mapped_column(Float)
    threshold: Mapped[float | None] = mapped_column(Float)
    page_number: Mapped[int | None] = mapped_column(Integer)
    span_start: Mapped[int | None] = mapped_column(Integer)
    span_end: Mapped[int | None] = mapped_column(Integer)
    bboxes: Mapped[list | None] = mapped_column(JSONB)
    extractor_version: Mapped[str] = mapped_column(String(50), nullable=False)
    # pending | confirmed | corrected | rejected
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    review_reasons: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    final_value: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("run_id", "name"),
        Index("ix_extracted_fields_document", "document_id"),
    )


class TypeReading(TimestampMixin, Base):
    """What the rules of one document type found in a run, kept until the document is decided, so
    that the fields are there when a reviewer changes the type
    (docs/architecture.md)."""

    __tablename__ = "type_readings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    document_type: Mapped[str] = mapped_column(String(50), nullable=False)
    fields: Mapped[list] = mapped_column(JSONB, nullable=False)  # columns of extracted_fields
    checks: Mapped[list] = mapped_column(JSONB, nullable=False)  # columns of validation_results
    routing: Mapped[dict] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("run_id", "document_type"),
        Index("ix_type_readings_document", "document_id"),
    )


class SuggestionRequest(TimestampMixin, Base):
    """A reviewer's question to the connected language model, and its answer (ADR 0018). The answers
    never become field values by themselves. Kept until the document is decided."""

    __tablename__ = "suggestion_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    document_type: Mapped[str] = mapped_column(String(50), nullable=False)
    asked: Mapped[list] = mapped_column(JSONB, nullable=False)  # names of the fields, and "document_type"
    # Where the person was told the document goes. A worker set up differently doesn't send it.
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    service: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # pending | running | succeeded | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(200))
    answers: Mapped[list | None] = mapped_column(JSONB)  # [{field, value, page}]; the type has no page
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("run_id", "document_type"),
        Index("ix_suggestion_requests_document", "document_id"),
        Index("ix_suggestion_requests_open", "created_at",
              postgresql_where=text("status IN ('pending', 'running')")),
    )


class ValidationResult(TimestampMixin, Base):
    __tablename__ = "validation_results"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    phase: Mapped[str] = mapped_column(String(20), nullable=False)  # prediction|approval
    rule_id: Mapped[str] = mapped_column(String(60), nullable=False)
    ruleset_version: Mapped[str] = mapped_column(String(20), nullable=False)
    field_name: Mapped[str | None] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(10), nullable=False)  # error|warning
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (Index("ix_validation_results_run", "run_id"),)


class ReviewDecision(TimestampMixin, Base):
    """Immutable record of a human review action with before/after values."""

    __tablename__ = "review_decisions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reviewer_label: Mapped[str] = mapped_column(String(200), nullable=False)
    # confirm_field | correct_field | reject_field | confirm_type | reclassify | approve | reject
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    target: Mapped[str] = mapped_column(String(60), nullable=False)
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    comment: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_review_decisions_document", "document_id"),)


class ApprovedResult(TimestampMixin, Base):
    """Approved, human-signed-off output exposed to integration clients."""

    __tablename__ = "approved_results"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    document_type: Mapped[str] = mapped_column(String(50), nullable=False)
    fields: Mapped[dict] = mapped_column(JSONB, nullable=False)
    provenance: Mapped[dict] = mapped_column(JSONB, nullable=False)
    approved_by: Mapped[str] = mapped_column(String(200), nullable=False)
    approval_mode: Mapped[str] = mapped_column(String(20), nullable=False)  # human|auto
    amount_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_approved_results_created", "created_at"),
        Index("ix_approved_results_document", "document_id"),
        # At most one result per document counts at a time.
        Index("uq_approved_results_active_doc", "document_id", unique=True,
              postgresql_where=text("superseded_at IS NULL")),
    )


class ResultChange(Base):
    """The latest thing that happened to a document's published result. Kept after the document's
    content is deleted, so it holds none."""

    __tablename__ = "result_changes"

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    change: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(20))  # of a withdrawal
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "(kind = 'approved' AND reason IS NULL) OR "
            "(kind = 'withdrawn' AND reason IS NOT NULL AND reason IN ('rejected', 'deleted', 'retention'))",
            name="kind_and_reason",
        ),
    )

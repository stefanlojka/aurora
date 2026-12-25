from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, new_id


class ModelVersion(TimestampMixin, Base):
    """Deployable model version known to AURORA.

    MLflow (optional) tracks experiments; this table is the operational registry
    the inference worker reads: which artifact is in production, its integrity
    hash, the dataset it was trained on and the evaluation evidence.
    """

    __tablename__ = "model_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    # candidate | production | archived | rolled_back
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="candidate")
    algorithm: Mapped[str] = mapped_column(String(200), nullable=False)
    artifact_key: Mapped[str] = mapped_column(String(300), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_sha256: Mapped[str | None] = mapped_column(String(64))
    dataset_version: Mapped[str] = mapped_column(String(100), nullable=False)
    # The extraction rules its results were measured with. The rules themselves are part of the
    # worker's code: a promotion or rollback doesn't change them (ADR 0006).
    extractor_version: Mapped[str | None] = mapped_column(String(50))
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    thresholds: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    quality_gates: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    report_markdown: Mapped[str | None] = mapped_column(Text)
    training_run_id: Mapped[str | None] = mapped_column(String(100))  # MLflow run id if tracked
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    promoted_by: Mapped[str | None] = mapped_column(String(200))

    @property
    def metadata_key(self) -> str:
        """The package's metadata.json, stored next to the artifact by `register_package`."""
        return self.artifact_key.rsplit("/", 1)[0] + "/metadata.json"

    __table_args__ = (
        UniqueConstraint("name", "version"),
        # At most one production version per model name.
        Index(
            "uq_model_versions_one_production",
            "name",
            unique=True,
            postgresql_where=text("stage = 'production'"),
        ),
    )

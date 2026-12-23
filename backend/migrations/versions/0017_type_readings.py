"""what the rules of each document type found, kept until the document is decided

A reviewer who changes a document's type gets the new type's fields filled in from here
(docs/architecture/fields-after-a-type-change.md). Documents processed before this migration have
no readings: their type change leaves the new fields empty, as before.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-23 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "type_readings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_type", sa.String(length=50), nullable=False),
        sa.Column("fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("checks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("routing", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE",
                                name=op.f("fk_type_readings_document_id_documents")),
        sa.ForeignKeyConstraint(["run_id"], ["processing_runs.id"], ondelete="CASCADE",
                                name=op.f("fk_type_readings_run_id_processing_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_type_readings")),
        sa.UniqueConstraint("run_id", "document_type", name=op.f("uq_type_readings_run_id")),
    )
    op.create_index("ix_type_readings_document", "type_readings", ["document_id"])


def downgrade() -> None:
    op.drop_table("type_readings")

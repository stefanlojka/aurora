"""questions to a connected language model and its answers (ADR 0018)

Empty unless an operator connects a language model.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-25 20:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "suggestion_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_type", sa.String(length=50), nullable=False),
        sa.Column("asked", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("service", sa.String(length=255), nullable=False),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=200), nullable=True),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE",
                                name=op.f("fk_suggestion_requests_document_id_documents")),
        sa.ForeignKeyConstraint(["run_id"], ["processing_runs.id"], ondelete="CASCADE",
                                name=op.f("fk_suggestion_requests_run_id_processing_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_suggestion_requests")),
        sa.UniqueConstraint("run_id", "document_type", name=op.f("uq_suggestion_requests_run_id")),
    )
    op.create_index("ix_suggestion_requests_document", "suggestion_requests", ["document_id"])
    op.create_index("ix_suggestion_requests_open", "suggestion_requests", ["created_at"],
                    postgresql_where=sa.text("status IN ('pending', 'running')"))


def downgrade() -> None:
    op.drop_table("suggestion_requests")

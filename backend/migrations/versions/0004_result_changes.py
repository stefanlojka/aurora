"""changes of published results, for connected systems

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-13 19:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The results published when the migration runs, in the order they were approved.
LIST_PUBLISHED_RESULTS = """
    INSERT INTO result_changes (document_id, change, kind, changed_at)
    SELECT document_id, row_number() OVER (ORDER BY max(created_at), document_id), 'approved', max(created_at)
    FROM approved_results WHERE superseded_at IS NULL GROUP BY document_id
"""


def upgrade() -> None:
    op.create_table(
        "result_changes",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("change", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(kind = 'approved' AND reason IS NULL) OR "
            "(kind = 'withdrawn' AND reason IS NOT NULL AND reason IN ('rejected', 'deleted', 'retention'))",
            name=op.f("ck_result_changes_kind_and_reason"),
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"],
                                name=op.f("fk_result_changes_document_id_documents"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("document_id", name=op.f("pk_result_changes")),
        sa.UniqueConstraint("change", name=op.f("uq_result_changes_change")),
    )
    op.execute(LIST_PUBLISHED_RESULTS)


def downgrade() -> None:
    op.drop_table("result_changes")

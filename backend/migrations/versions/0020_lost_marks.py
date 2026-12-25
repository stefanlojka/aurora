"""words of a page whose å, ä, ö or é only the second reading has (ADR 0018)

Pages read before have none, so a suggested name on them gets no warning. Reprocessing adds them.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-26 00:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("document_pages",
                  sa.Column("lost_marks", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("document_pages", "lost_marks")

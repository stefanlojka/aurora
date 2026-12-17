"""keep a document's deletion reason on the document, not in the audit trail

The reason an admin types can name a person ("request from …"), and `audit_events` can't be
changed. It is now kept in `documents.deletion_reason`, which can be cleared, and the audit event
says only who deleted the document, when, and whether by request or by the retention policy.
Deletions recorded before this migration keep their reason in the audit trail.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-17 20:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("deletion_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "deletion_reason")

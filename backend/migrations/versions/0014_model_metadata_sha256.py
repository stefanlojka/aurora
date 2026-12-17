"""record metadata.json SHA-256 on model_versions

Workers verify model.joblib against artifact_sha256 before unpickling; recording
metadata_sha256 lets them verify metadata.json (which gates the ML environment check)
before trusting it as well. Existing rows keep NULL until re-registered.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-17 16:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("model_versions", sa.Column("metadata_sha256", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("model_versions", "metadata_sha256")

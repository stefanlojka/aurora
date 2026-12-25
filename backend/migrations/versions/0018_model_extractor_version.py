"""record on model_versions which extraction rules a version was measured with

The rules run from the worker's code, not from the model package, so a promotion or a rollback
doesn't change them. With this column the registry can show when a version's extraction results
were measured with other rules than the ones in use. Existing rows are filled in from their
stored metadata.json by `python -m app.cli record-model-hashes` (scripts/bootstrap.sh).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-25 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("model_versions", sa.Column("extractor_version", sa.String(length=50), nullable=True))


def downgrade() -> None:
    op.drop_column("model_versions", "extractor_version")

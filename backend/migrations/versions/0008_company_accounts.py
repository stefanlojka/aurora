"""connect users with their company account

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-14 20:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("oidc_issuer", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("oidc_subject", sa.String(length=255), nullable=True))
    op.create_unique_constraint(op.f("uq_users_oidc_issuer"), "users", ["oidc_issuer", "oidc_subject"])


def downgrade() -> None:
    op.drop_constraint(op.f("uq_users_oidc_issuer"), "users", type_="unique")
    op.drop_column("users", "oidc_subject")
    op.drop_column("users", "oidc_issuer")

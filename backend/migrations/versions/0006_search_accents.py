"""search without accents

Text search configuration `aurora`: like `simple`, but accents are removed. It is part of the
database, so backups contain it. Adding the column again computes it for every page;
document_pages is locked meanwhile (about 1 s for 20,000 pages).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-14 12:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _replace_search_vector(configuration: str) -> None:
    op.drop_column("document_pages", "search_vector")  # and its index
    op.add_column("document_pages", sa.Column(
        "search_vector", postgresql.TSVECTOR(),
        sa.Computed(f"to_tsvector('{configuration}', text)", persisted=True), nullable=False))
    op.create_index("ix_document_pages_search", "document_pages", ["search_vector"], unique=False,
                    postgresql_using="gin")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute("CREATE TEXT SEARCH CONFIGURATION aurora (COPY = simple)")
    # Every kind of word that can contain an accented letter.
    op.execute("ALTER TEXT SEARCH CONFIGURATION aurora ALTER MAPPING FOR "
               "word, hword, hword_part, numword, numhword, hword_numpart WITH unaccent, simple")
    _replace_search_vector("aurora")


def downgrade() -> None:
    _replace_search_vector("simple")
    op.execute("DROP TEXT SEARCH CONFIGURATION aurora")
    op.execute("DROP EXTENSION unaccent")

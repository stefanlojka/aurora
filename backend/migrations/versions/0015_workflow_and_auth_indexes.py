"""add workflow lookup/uniqueness indexes and auth cleanup indexes

- Partial unique index on active approved_results(document_id) prevents duplicate published rows.
- Lookup indexes on approved_results, validation_results, extracted_fields, and
  classification_predictions eliminate full-table scans on results, deletion, and supplier checks.
- Partial index on running stage_executions(locked_until) speeds up lease-expiry reconciliation.
- Timestamp indexes on login_throttle and ended_sessions avoid full-table scans on auth traffic.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-17 16:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_approved_results_active_doc",
        "approved_results",
        ["document_id"],
        unique=True,
        postgresql_where=sa.text("superseded_at IS NULL"),
    )
    op.create_index("ix_approved_results_document", "approved_results", ["document_id"])
    op.create_index("ix_validation_results_run", "validation_results", ["run_id"])
    op.create_index("ix_extracted_fields_document", "extracted_fields", ["document_id"])
    op.create_index(
        "ix_classification_predictions_document", "classification_predictions", ["document_id"]
    )
    op.create_index(
        "ix_stage_running_locked",
        "stage_executions",
        ["locked_until"],
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index("ix_login_throttle_window", "login_throttle", ["window_started_at"])
    op.create_index("ix_ended_sessions_expires", "ended_sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_ended_sessions_expires", table_name="ended_sessions")
    op.drop_index("ix_login_throttle_window", table_name="login_throttle")
    op.drop_index("ix_stage_running_locked", table_name="stage_executions")
    op.drop_index("ix_classification_predictions_document", table_name="classification_predictions")
    op.drop_index("ix_extracted_fields_document", table_name="extracted_fields")
    op.drop_index("ix_validation_results_run", table_name="validation_results")
    op.drop_index("ix_approved_results_document", table_name="approved_results")
    op.drop_index("uq_approved_results_active_doc", table_name="approved_results")

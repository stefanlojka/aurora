"""the job queue in PostgreSQL

A pending stage may be taken by a worker from `available_at` on (docs/architecture/postgres-job-queue.md).
Stages that are waiting now become ready at once: a retry that was waiting for its delay runs
a little early, which is harmless.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-15 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("stage_executions",
                  sa.Column("available_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_stage_ready", "stage_executions", ["stage", "available_at"],
                    postgresql_where=sa.text("status = 'pending' AND available_at IS NOT NULL"))
    op.execute("""
        UPDATE stage_executions AS stage SET available_at = now()
        FROM processing_runs AS run
        WHERE run.id = stage.run_id
            AND stage.status = 'pending'
            AND run.status IN ('queued', 'running')
            AND (stage.stage = 'ocr' OR EXISTS (
                SELECT 1 FROM stage_executions AS ocr
                WHERE ocr.run_id = stage.run_id AND ocr.stage = 'ocr' AND ocr.status = 'succeeded'))
    """)


def downgrade() -> None:
    op.drop_index("ix_stage_ready", table_name="stage_executions")
    op.drop_column("stage_executions", "available_at")

"""remove document texts that deletions and reprocessing left behind

Deleting a document kept the messages in its runs' routing and validation results, which can hold
values from it. And a document that was processed again kept the type of its earlier run, which then
counted instead of the new prediction. New deletions and runs no longer do either; this cleans up
what is there.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-15 20:00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        DELETE FROM validation_results USING processing_runs AS run, documents AS document
        WHERE run.id = validation_results.run_id AND document.id = run.document_id
            AND document.deleted_at IS NOT NULL
    """)
    op.execute("""
        UPDATE processing_runs AS run
        SET routing = jsonb_strip_nulls(jsonb_build_object(
            'decision', run.routing -> 'decision', 'review_required', run.routing -> 'review_required'))
        FROM documents AS document
        WHERE document.id = run.document_id AND document.deleted_at IS NOT NULL
            AND jsonb_typeof(run.routing) = 'object'
    """)
    # An approved or rejected document's type was set for its current run, and so was one that a
    # reviewer chose in that run.
    op.execute("""
        UPDATE documents AS document SET document_type = NULL
        WHERE document.document_type IS NOT NULL
            AND document.status NOT IN ('APPROVED', 'REJECTED')
            AND NOT EXISTS (
                SELECT 1 FROM review_decisions AS decision
                WHERE decision.run_id = document.current_run_id AND decision.action = 'reclassify')
    """)


def downgrade() -> None:
    """The removed texts can't be brought back, and nothing needs them."""

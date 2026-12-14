"""count a supplier's approved invoices

The inference worker can't read approved results. It may call this function, which returns only
a number. `init` decides who may call it (app/core/db_roles.py), also after a restore, which
leaves access rights out.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-14 19:30:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # It runs with its owner's rights, so it names every schema and trusts no search path.
    op.execute("""
        CREATE FUNCTION aurora_supplier_approvals(for_document uuid, vendor text, vendor_iban text)
        RETURNS integer LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT count(DISTINCT result.document_id)::integer
            FROM public.documents AS this
            JOIN public.documents AS other
                ON other.access_group = this.access_group AND other.id <> this.id
            JOIN public.approved_results AS result ON result.document_id = other.id
            WHERE this.id = for_document
                AND result.superseded_at IS NULL
                AND result.approval_mode = 'human'
                AND result.document_type = 'invoice'
                AND result.fields->>'iban' = vendor_iban
                AND lower(regexp_replace(btrim(result.fields->>'vendor_name'), '\\s+', ' ', 'g'))
                    = lower(regexp_replace(btrim(vendor), '\\s+', ' ', 'g'))
        $$""")
    op.execute("REVOKE ALL ON FUNCTION aurora_supplier_approvals(uuid, text, text) FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION aurora_supplier_approvals(uuid, text, text)")

"""tell whether a known supplier's IBAN is new

A vendor at the top of an invoice is no longer questioned, unless people approved invoices with
this name before and none of them has this IBAN. Like `aurora_supplier_approvals` (0009), the
inference worker may call this function but can't read approved results; `init` decides who may
call it (app/core/db_roles.py), also after a restore.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-16 22:00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # It runs with its owner's rights, so it names every schema and trusts no search path.
    # Without any approved invoice of this name, bool_and returns null: the supplier isn't known.
    op.execute("""
        CREATE FUNCTION aurora_supplier_iban_is_new(for_document uuid, vendor text, vendor_iban text)
        RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT coalesce(bool_and(coalesce(result.fields->>'iban', '') <> coalesce(vendor_iban, '')), false)
            FROM public.documents AS this
            JOIN public.documents AS other
                ON other.access_group = this.access_group AND other.id <> this.id
            JOIN public.approved_results AS result ON result.document_id = other.id
            WHERE this.id = for_document
                AND result.superseded_at IS NULL
                AND result.approval_mode = 'human'
                AND result.document_type = 'invoice'
                AND lower(regexp_replace(btrim(result.fields->>'vendor_name'), '\\s+', ' ', 'g'))
                    = lower(regexp_replace(btrim(vendor), '\\s+', ' ', 'g'))
        $$""")
    op.execute("REVOKE ALL ON FUNCTION aurora_supplier_iban_is_new(uuid, text, text) FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION aurora_supplier_iban_is_new(uuid, text, text)")

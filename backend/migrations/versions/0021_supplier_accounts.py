"""know a supplier by its British bank account too

The two functions of 0009 and 0013 compared the IBAN alone. Both now also take a sort code and
account number, written as "10-20-30 12345678", or '' where the invoice has none (ADR 0021). As
before, the inference worker may call them but can't read approved results; `init` decides who may
call them (app/core/db_roles.py), also after a restore.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-26 23:30:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The approved invoices of this vendor in the document's group, and what they say about the account.
# An earlier one has the same account if one kind of number is the same and the other doesn't
# differ. A British account that is the same doesn't vouch for an IBAN that nobody approved.
APPROVED = """
    SELECT earlier.document_id,
        coalesce(vendor_iban <> '' AND earlier.iban = vendor_iban
            AND (vendor_account = '' OR earlier.account IN ('', vendor_account))
          OR vendor_account <> '' AND earlier.account = vendor_account
            AND (vendor_iban = '' OR earlier.iban = vendor_iban), false) AS same_account,
        vendor_iban = '' AND vendor_account = '' AND earlier.iban = '' AND earlier.account = ''
            AS neither_has_one
    FROM (
        SELECT result.document_id, coalesce(result.fields->>'iban', '') AS iban,
            coalesce((result.fields->>'sort_code') || ' ' || (result.fields->>'account_number'), '')
                AS account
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
    ) AS earlier
"""


def _create(name: str, returns: str, answer: str) -> None:
    # It runs with its owner's rights, so it names every schema and trusts no search path.
    op.execute(f"""
        CREATE FUNCTION {name}(for_document uuid, vendor text, vendor_iban text, vendor_account text)
        RETURNS {returns} LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT {answer} FROM ({APPROVED}) AS approved
        $$""")
    op.execute(f"REVOKE ALL ON FUNCTION {name}(uuid, text, text, text) FROM PUBLIC")


def upgrade() -> None:
    op.execute("DROP FUNCTION aurora_supplier_approvals(uuid, text, text)")
    op.execute("DROP FUNCTION aurora_supplier_iban_is_new(uuid, text, text)")
    _create("aurora_supplier_approvals", "integer",
            "(count(DISTINCT document_id) FILTER (WHERE same_account))::integer")
    # Without any approved invoice of this name, bool_and returns null: the supplier isn't known.
    _create("aurora_supplier_account_is_new", "boolean",
            "coalesce(bool_and(NOT same_account AND NOT neither_has_one), false)")


def downgrade() -> None:
    op.execute("DROP FUNCTION aurora_supplier_account_is_new(uuid, text, text, text)")
    op.execute("DROP FUNCTION aurora_supplier_approvals(uuid, text, text, text)")
    vendor = """lower(regexp_replace(btrim(result.fields->>'vendor_name'), '\\s+', ' ', 'g'))
                = lower(regexp_replace(btrim(vendor), '\\s+', ' ', 'g'))"""
    for name, returns, answer, condition in (
        ("aurora_supplier_approvals", "integer", "count(DISTINCT result.document_id)::integer",
         "AND result.fields->>'iban' = vendor_iban"),
        ("aurora_supplier_iban_is_new", "boolean",
         "coalesce(bool_and(coalesce(result.fields->>'iban', '') <> coalesce(vendor_iban, '')), false)", ""),
    ):
        op.execute(f"""
            CREATE FUNCTION {name}(for_document uuid, vendor text, vendor_iban text)
            RETURNS {returns} LANGUAGE sql STABLE SECURITY DEFINER
            SET search_path = pg_catalog, pg_temp AS $$
                SELECT {answer}
                FROM public.documents AS this
                JOIN public.documents AS other
                    ON other.access_group = this.access_group AND other.id <> this.id
                JOIN public.approved_results AS result ON result.document_id = other.id
                WHERE this.id = for_document
                    AND result.superseded_at IS NULL
                    AND result.approval_mode = 'human'
                    AND result.document_type = 'invoice'
                    {condition}
                    AND {vendor}
            $$""")
        op.execute(f"REVOKE ALL ON FUNCTION {name}(uuid, text, text) FROM PUBLIC")

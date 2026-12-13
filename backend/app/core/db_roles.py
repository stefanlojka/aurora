"""Least-privilege PostgreSQL roles for the workers (ADR 0013).

Each worker connects as its own role that can touch only what its stage needs. The OCR
worker parses untrusted files with native code (pdfium, Tesseract), so it is the service
most likely to be compromised; the inference worker handles the text of those files, and
the maintenance worker deletes expired documents. None of them can read users or API keys,
and none can change or delete audit events. Only the API and `init` use the owner role.

`ensure_role` is idempotent and runs on every deployment (scripts/bootstrap.sh) after
the migrations: it revokes everything first, so a privilege removed here is removed
from the database too, and tables added later stay closed until listed here.
"""

from __future__ import annotations

import re

from psycopg import sql
from sqlalchemy.engine import Connection

from app.core.config import Settings

# table -> privileges. Column lists restrict a privilege to those columns.
Grants = dict[str, tuple[str, ...]]

# Claim, renew, finish and fail a stage. Audit events are insert only; the new row's id is
# read back (RETURNING), nothing else.
_STAGE: Grants = {
    "documents": ("SELECT", "UPDATE"),
    "processing_runs": ("SELECT", "UPDATE"),
    "stage_executions": ("SELECT", "UPDATE"),
    "audit_events": ("INSERT", "SELECT (id)"),
}

OCR_GRANTS: Grants = {
    **_STAGE,
    # DELETE replaces the pages of a retried attempt.
    "document_pages": ("SELECT", "INSERT", "DELETE"),
}

INFERENCE_GRANTS: Grants = {
    **_STAGE,
    "document_pages": ("SELECT",),
    "model_versions": ("SELECT",),
    # DELETE replaces the results of a retried attempt.
    "classification_predictions": ("SELECT", "INSERT", "DELETE"),
    "extracted_fields": ("SELECT", "INSERT", "DELETE"),
    "validation_results": ("SELECT", "INSERT", "DELETE"),
}

# Added only while AURORA_AUTO_APPROVE_STRAIGHT_THROUGH is on: otherwise a person approves
# every result, and the inference worker can't publish one.
AUTO_APPROVE_GRANTS: Grants = {
    "extracted_fields": ("SELECT", "INSERT", "DELETE", "UPDATE (status, final_value)"),
    "approved_results": ("SELECT", "INSERT", "UPDATE (superseded_at)"),
    "review_decisions": ("INSERT",),
}

MAINTENANCE_GRANTS: Grants = {
    # Recovering stuck runs needs what the stages need.
    **_STAGE,
    # Deleting an expired document removes its content and redacts its review decisions.
    "document_pages": ("SELECT", "DELETE"),
    "classification_predictions": ("SELECT", "DELETE"),
    "extracted_fields": ("SELECT", "DELETE"),
    "approved_results": ("SELECT", "DELETE"),
    "review_decisions": ("SELECT", "UPDATE (before, after, comment)"),
}

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def service_roles(settings: Settings) -> list[tuple[str, str | None, Grants]]:
    """(role, password, grants) of every worker. A password is None when it isn't set."""
    inference = INFERENCE_GRANTS | (AUTO_APPROVE_GRANTS if settings.auto_approve_straight_through else {})
    return [
        (settings.ocr_db_role, settings.ocr_db_password, OCR_GRANTS),
        (settings.inference_db_role, settings.inference_db_password, inference),
        (settings.maintenance_db_role, settings.maintenance_db_password, MAINTENANCE_GRANTS),
    ]


def ensure_role(conn: Connection, role: str, password: str, grants: Grants) -> None:
    """Create or update `role` and set its privileges in the connected database."""
    if not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"invalid role name {role!r}")
    if len(password) < 16:
        raise ValueError(f"the database password of {role} must have >= 16 characters")
    raw = conn.connection.dbapi_connection
    name = sql.Identifier(role)
    with raw.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
        verb = "ALTER" if cur.fetchone() else "CREATE"
        # Passwords can't be bound parameters in DDL; Literal quotes it safely.
        cur.execute(sql.SQL(verb + " ROLE {} WITH LOGIN NOINHERIT NOCREATEDB NOCREATEROLE "
                            "PASSWORD {}").format(name, sql.Literal(password)))
        cur.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(name))
        cur.execute(sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(name))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name))
        for table, privileges in grants.items():
            for privilege in privileges:
                cur.execute(sql.SQL("GRANT " + privilege + " ON TABLE {} TO {}").format(
                    sql.Identifier(table), name))
        cur.execute("SELECT pg_get_serial_sequence('audit_events', 'id')")
        sequence = cur.fetchone()[0]
        if sequence:
            cur.execute(sql.SQL("GRANT USAGE ON SEQUENCE {} TO {}").format(
                sql.SQL(sequence), name))

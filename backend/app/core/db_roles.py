"""Least-privilege PostgreSQL role for the OCR worker.

The OCR worker parses untrusted files with native code (pdfium, Tesseract), so it is the
service most likely to be compromised. It connects as its own role that can touch only
what an OCR stage needs: claim and finish stages, write page text, and append audit
events. It cannot read users, API keys, predictions, review decisions or approved
results, and cannot change or delete audit events.

`ensure_ocr_role` is idempotent and runs on every deployment (scripts/bootstrap.sh) after
the migrations: it revokes everything first, so a privilege removed here is removed
from the database too, and tables added later stay closed until listed here.
"""

from __future__ import annotations

import re

from psycopg import sql
from sqlalchemy.engine import Connection

# table -> privileges. Column lists restrict a privilege to those columns.
OCR_GRANTS: dict[str, tuple[str, ...]] = {
    "documents": ("SELECT", "UPDATE"),
    "processing_runs": ("SELECT", "UPDATE"),
    "stage_executions": ("SELECT", "UPDATE"),
    # DELETE replaces the pages of a retried attempt.
    "document_pages": ("SELECT", "INSERT", "DELETE"),
    # Insert only; the new row's id is read back (RETURNING), nothing else.
    "audit_events": ("INSERT", "SELECT (id)"),
}

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def ensure_ocr_role(conn: Connection, role: str, password: str) -> None:
    """Create or update `role` and set its privileges in the connected database."""
    if not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"invalid role name {role!r}")
    if len(password) < 16:
        raise ValueError("the OCR worker's database password must have >= 16 characters")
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
        for table, privileges in OCR_GRANTS.items():
            for privilege in privileges:
                cur.execute(sql.SQL("GRANT " + privilege + " ON TABLE {} TO {}").format(
                    sql.Identifier(table), name))
        cur.execute("SELECT pg_get_serial_sequence('audit_events', 'id')")
        sequence = cur.fetchone()[0]
        if sequence:
            cur.execute(sql.SQL("GRANT USAGE ON SEQUENCE {} TO {}").format(
                sql.SQL(sequence), name))

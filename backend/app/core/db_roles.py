"""Least-privilege PostgreSQL roles for the workers and the API (ADR 0013).

Each worker connects as its own role that can touch only what its stage needs. The OCR
worker parses untrusted files with native code (pdfium, Tesseract), so it is the service
most likely to be compromised; the inference worker handles the text of those files, and
the maintenance worker deletes expired documents. None of them can read users or API keys,
and none can change or delete audit events.

The API's role uses every table, but changes only the columns its code changes, and it can't
touch the schema, past audit events or a model's recorded evidence. The integration tests run
the API as this role. Only `init` uses the owner role, which is a superuser.

The backup's role may read every table and change nothing.

`ensure_role` is idempotent and runs on every deployment (scripts/bootstrap.sh) after
the migrations: it revokes everything first, so a privilege removed here is removed
from the database too, and tables added later stay closed until listed here.
"""

from __future__ import annotations

import re

from psycopg import sql
from sqlalchemy.engine import Connection

from app.core.config import Settings

# table -> privileges. Column lists restrict a privilege to those columns. EXECUTE is for a function.
Grants = dict[str, tuple[str, ...]]

# Returns how many of a supplier's invoices people approved, and nothing else (migration 0021).
SUPPLIER_APPROVALS = "aurora_supplier_approvals(uuid, text, text, text)"
# Returns whether people approved this supplier's invoices only with another account (migration 0021).
SUPPLIER_ACCOUNT_IS_NEW = "aurora_supplier_account_is_new(uuid, text, text, text)"


def _stage(documents: str = "", runs: str = "") -> Grants:
    """Claim, renew, finish and fail a stage, plus the named columns of `documents` and
    `processing_runs`. No worker can move a document to another group or file, or a run or stage to
    another document. Audit events are insert only; the new row's id is read back (RETURNING),
    nothing else."""
    return {
        "documents": ("SELECT", f"UPDATE (status, failure_reason, updated_at{documents})"),
        "processing_runs": ("SELECT", f"UPDATE (status, error, finished_at{runs})"),
        "stage_executions": ("SELECT", "UPDATE (status, attempts, max_attempts, last_error, locked_until, "
                             "waiting_since, available_at, engine, started_at, finished_at, duration_ms, "
                             "updated_at)"),
        "audit_events": ("INSERT", "SELECT (id)"),
    }


OCR_GRANTS: Grants = {
    **_stage(documents=", page_count"),
    # DELETE replaces the pages of a retried attempt.
    "document_pages": ("SELECT", "INSERT", "DELETE"),
}

INFERENCE_GRANTS: Grants = {
    **_stage(runs=", routing"),
    "document_pages": ("SELECT",),
    "model_versions": ("SELECT",),
    SUPPLIER_APPROVALS: ("EXECUTE",),
    SUPPLIER_ACCOUNT_IS_NEW: ("EXECUTE",),
    # DELETE replaces the results of a retried attempt.
    "classification_predictions": ("SELECT", "INSERT", "DELETE"),
    "extracted_fields": ("SELECT", "INSERT", "DELETE"),
    "type_readings": ("SELECT", "INSERT", "DELETE"),
    "validation_results": ("SELECT", "INSERT", "DELETE"),
}

# Added only while AURORA_AUTO_APPROVE_STRAIGHT_THROUGH is on: otherwise a person approves
# every result, and the inference worker can't publish one.
AUTO_APPROVE_GRANTS: Grants = {
    "documents": _stage(documents=", document_type")["documents"],
    "extracted_fields": ("SELECT", "INSERT", "DELETE", "UPDATE (status, final_value)"),
    "approved_results": ("SELECT", "INSERT", "UPDATE (superseded_at)"),
    "result_changes": ("SELECT", "INSERT", "UPDATE (change, kind, reason, changed_at)"),
    "review_decisions": ("INSERT",),
}

# Sends document texts to the connected language model, so it is the only worker with a way out of
# its network. It reads page texts, answers requests, and can change nothing else.
SUGGESTIONS_GRANTS: Grants = {
    "documents": ("SELECT (id, status, access_group, current_run_id, deleted_at)",),
    "document_pages": ("SELECT (run_id, page_number, text, lost_marks)",),
    "suggestion_requests": ("SELECT", "UPDATE (status, attempts, locked_until, error, answers, finished_at)"),
}

MAINTENANCE_GRANTS: Grants = {
    # Recovering stuck runs needs what the stages need. Deleting an expired document removes its
    # content, blanks its name, keeps the reason and redacts its routing and review decisions.
    **_stage(documents=", filename, deleted_at, deletion_reason", runs=", routing"),
    "document_pages": ("SELECT", "DELETE"),
    "classification_predictions": ("SELECT", "DELETE"),
    "extracted_fields": ("SELECT", "DELETE"),
    "type_readings": ("SELECT", "DELETE"),
    "suggestion_requests": ("SELECT", "DELETE"),
    "validation_results": ("SELECT", "DELETE"),
    "approved_results": ("SELECT", "DELETE"),
    # Announces that a deleted document's result is withdrawn.
    "result_changes": ("SELECT", "UPDATE (change, kind, reason, changed_at)"),
    "review_decisions": ("SELECT", "UPDATE (before, after, comment)"),
    # Cleaning up after failed uploads.
    "pending_uploads": ("SELECT", "DELETE"),
    # Its timetable (app/core/schedule.py): adds missing jobs, takes due ones.
    "scheduled_jobs": ("SELECT", "INSERT", "UPDATE"),
}

# The integration tests run the API as this role, so a feature that needs more fails there.
# Passwords, emails and a model's checksum, metrics and gates are missing on purpose: no
# endpoint changes them.
API_GRANTS: Grants = {
    "users": ("SELECT", "INSERT", "UPDATE (role, access_groups, is_active, token_version, "
              "oidc_issuer, oidc_subject)"),
    "api_keys": ("SELECT", "INSERT", "UPDATE (last_used_at, revoked_at)"),
    "ended_sessions": ("SELECT", "INSERT", "DELETE"),
    "login_throttle": ("SELECT", "INSERT", "DELETE", "UPDATE (window_started_at, failures, locked_until)"),
    "documents": ("SELECT", "INSERT",
                  "UPDATE (status, document_type, failure_reason, current_run_id, filename, deleted_at, "
                  "deletion_reason, updated_at)"),
    # SELECT is for the WHERE of the DELETE.
    "pending_uploads": ("SELECT", "INSERT", "DELETE"),
    # `routing` and `error` to remove a deleted document's texts from them.
    "processing_runs": ("SELECT", "INSERT", "UPDATE (status, routing, error)"),
    "stage_executions": ("SELECT", "INSERT"),
    # DELETE removes a deleted document's content.
    "document_pages": ("SELECT", "DELETE"),
    "classification_predictions": ("SELECT", "DELETE"),
    "extracted_fields": ("SELECT", "INSERT", "DELETE",
                         "UPDATE (status, final_value, reviewed_by, reviewed_at)"),
    # Used when a reviewer changes the type, deleted when the document is decided.
    "type_readings": ("SELECT", "DELETE"),
    # The answers come from the suggestions worker.
    "suggestion_requests": ("SELECT", "INSERT", "DELETE"),
    "validation_results": ("SELECT", "INSERT", "DELETE"),
    # UPDATE redacts a deleted document's decisions.
    "review_decisions": ("SELECT", "INSERT", "UPDATE (before, after, comment)"),
    "approved_results": ("SELECT", "INSERT", "DELETE", "UPDATE (superseded_at)"),
    "result_changes": ("SELECT", "INSERT", "UPDATE (change, kind, reason, changed_at)"),
    "model_versions": ("SELECT", "UPDATE (stage, promoted_at, promoted_by)"),
    "audit_events": ("SELECT", "INSERT"),
    # The maintenance worker's timetable: no endpoint shows or changes it.
    "scheduled_jobs": (),
}

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def service_roles(settings: Settings) -> list[tuple[str, str | None, Grants]]:
    """(role, password, grants) of every service. A password is None when it isn't set."""
    inference = INFERENCE_GRANTS | (AUTO_APPROVE_GRANTS if settings.auto_approve_straight_through else {})
    return [
        (settings.api_db_role, settings.api_db_password, API_GRANTS),
        (settings.ocr_db_role, settings.ocr_db_password, OCR_GRANTS),
        (settings.inference_db_role, settings.inference_db_password, inference),
        (settings.maintenance_db_role, settings.maintenance_db_password, MAINTENANCE_GRANTS),
        (settings.suggestions_db_role, settings.suggestions_db_password, SUGGESTIONS_GRANTS),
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
        cur.execute(sql.SQL(verb + " ROLE {} WITH LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE "
                            "NOREPLICATION NOBYPASSRLS PASSWORD {}").format(name, sql.Literal(password)))
        cur.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(name))
        cur.execute(sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(name))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name))
        # PostgreSQL lets everyone call a new function, and a restore creates it anew.
        for function in (SUPPLIER_APPROVALS, SUPPLIER_ACCOUNT_IS_NEW):
            cur.execute(sql.SQL("REVOKE ALL ON FUNCTION " + function + " FROM PUBLIC, {}").format(name))
    grant(conn, role, grants)


def grant(conn: Connection, role: str, grants: Grants) -> None:
    """Give an existing `role` its privileges. A column dropped by a migration takes its
    privileges with it, so they are given again after every migration."""
    if not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"invalid role name {role!r}")
    name = sql.Identifier(role)
    with conn.connection.dbapi_connection.cursor() as cur:
        for table, privileges in grants.items():
            if privileges == ("EXECUTE",):
                cur.execute(sql.SQL("GRANT EXECUTE ON FUNCTION " + table + " TO {}").format(name))
                continue
            for privilege in privileges:
                cur.execute(sql.SQL("GRANT " + privilege + " ON TABLE {} TO {}").format(
                    sql.Identifier(table), name))
        cur.execute("SELECT pg_get_serial_sequence('audit_events', 'id')")
        sequence = cur.fetchone()[0]
        if sequence and "audit_events" in grants:
            cur.execute(sql.SQL("GRANT USAGE ON SEQUENCE {} TO {}").format(
                sql.SQL(sequence), name))


def ensure_backup_role(conn: Connection, role: str, password: str) -> None:
    """Create or update the read-only role that pg_dump uses.

    Runs after the migrations, so it covers new tables. The built-in pg_read_all_data would
    also show the password hashes of all database roles.
    """
    ensure_role(conn, role, password, {})
    with conn.connection.dbapi_connection.cursor() as cur:
        for kind in ("TABLES", "SEQUENCES"):
            cur.execute(sql.SQL("GRANT SELECT ON ALL " + kind + " IN SCHEMA public TO {}").format(
                sql.Identifier(role)))

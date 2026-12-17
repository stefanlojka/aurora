"""What the API's database role is refused (app/core/db_roles.py).

That it can do its job is shown by every other integration test: their `client` connects as
this role (conftest.py).
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.api.deps import get_db
from app.core import db_roles
from app.core.config import Settings
from app.core.db import Base

pytestmark = pytest.mark.integration


def test_the_tests_call_the_api_as_the_restricted_role(client):
    session = next(client.app.dependency_overrides[get_db]())
    assert session.scalar(text("SELECT current_user")) == "aurora_api_test"
    assert session.scalar(text("SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls "
                               "FROM pg_roles WHERE rolname = current_user")) is False


def test_init_gives_the_api_role_these_rights():
    roles = {name: (password, grants) for name, password, grants in db_roles.service_roles(
        Settings(_env_file=None, profile="test", api_db_password="x" * 20))}
    assert roles["aurora_api"] == ("x" * 20, db_roles.API_GRANTS)


def test_every_table_has_an_entry():
    """A new table needs a decision about what the API may do with it."""
    assert set(db_roles.API_GRANTS) == set(Base.metadata.tables)


@pytest.mark.parametrize("statement", [
    # beyond AURORA's tables
    "COPY audit_events TO PROGRAM 'true'",
    "COPY audit_events FROM '/etc/hostname'",
    "SELECT pg_read_file('/etc/hostname')",
    "SELECT rolpassword FROM pg_authid",
    "CREATE ROLE planted LOGIN",
    "CREATE TABLE planted (id int)",
    "ALTER TABLE users ADD COLUMN planted int",
    "DROP TABLE login_throttle",
    "SELECT * FROM alembic_version",
    "UPDATE alembic_version SET version_num = '0001'",
    # the audit trail
    "UPDATE audit_events SET action = 'x'",
    "DELETE FROM audit_events",
    "TRUNCATE audit_events",
    "ALTER TABLE audit_events DISABLE TRIGGER USER",
    "DROP FUNCTION aurora_reject_audit_mutation() CASCADE",
    "SET session_replication_role = replica",  # skips triggers
    # existing accounts and keys
    "UPDATE users SET password_hash = 'x'",
    "UPDATE users SET email = 'x'",
    "DELETE FROM users",
    "UPDATE api_keys SET key_hash = 'x'",
    "UPDATE api_keys SET user_id = gen_random_uuid()",
    "DELETE FROM api_keys",
    # a model's evidence
    "INSERT INTO model_versions DEFAULT VALUES",
    "UPDATE model_versions SET artifact_sha256 = 'x'",
    "UPDATE model_versions SET metadata_sha256 = 'x'",
    "UPDATE model_versions SET metrics = '{}'",
    "UPDATE model_versions SET quality_gates = '{}'",
    "DELETE FROM model_versions",
    # documents and results
    "UPDATE documents SET access_group = 'x'",
    "UPDATE documents SET sha256 = 'x'",
    "DELETE FROM documents",
    "UPDATE document_pages SET text = 'x'",
    "INSERT INTO classification_predictions DEFAULT VALUES",
    "UPDATE extracted_fields SET value = 'x'",
    "UPDATE review_decisions SET reviewer_label = 'x'",
    "DELETE FROM review_decisions",
    "UPDATE approved_results SET fields = '{}'",
    "DELETE FROM result_changes",
    "UPDATE pending_uploads SET created_at = now()",
    "UPDATE ended_sessions SET expires_at = now()",
    "UPDATE stage_executions SET status = 'x'",
])
def test_the_api_is_refused_what_its_code_never_does(api_sessions, statement):
    with api_sessions() as s, pytest.raises(DBAPIError) as refused:
        s.execute(text(statement))
    assert refused.value.orig.sqlstate == "42501", refused.value  # insufficient_privilege
    assert "append-only" not in str(refused.value), "stopped by the trigger, not by a missing right"

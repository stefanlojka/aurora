"""The backup's database account reads everything and changes nothing (app/core/db_roles.py)."""

from __future__ import annotations

import secrets
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from app.core import db_roles
from app.core.db import get_engine

pytestmark = pytest.mark.integration
ROLE = "aurora_backup_test"


@pytest.fixture
def backup(database):
    password = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        # An account that had more rights before loses them.
        db_roles.ensure_role(conn, ROLE, password, {"documents": ("SELECT", "DELETE"), "audit_events": ("INSERT",)})
        db_roles.ensure_backup_role(conn, ROLE, password)
    parts = urlsplit(database)
    netloc = f"{ROLE}:{password}@{parts.hostname}" + (f":{parts.port}" if parts.port else "")
    engine = create_engine(urlunsplit(parts._replace(netloc=netloc)))
    yield engine
    engine.dispose()


def test_it_reads_every_table_and_sequence(backup):
    with get_engine().connect() as owner:
        names = owner.scalars(text("SELECT c.oid::regclass::text FROM pg_class c JOIN pg_namespace n "
                                   "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r', 'S')")).all()
    assert {"users", "api_keys", "audit_events", "alembic_version", "audit_events_id_seq"} <= set(names)
    with backup.connect() as conn:
        for name in names:
            conn.execute(text(f"SELECT * FROM {name} LIMIT 1"))  # noqa: S608 - names from the catalogue


@pytest.mark.parametrize("statement", [
    "INSERT INTO documents (id) VALUES (gen_random_uuid())",
    "UPDATE documents SET status = 'APPROVED'",
    "DELETE FROM documents",
    "INSERT INTO audit_events (action) VALUES ('x')",
    "SELECT nextval('audit_events_id_seq')",
    "TRUNCATE result_changes",
    "DROP TABLE documents",
    "CREATE TABLE notes (id int)",
    "CREATE ROLE other",
    "SET ROLE pg_read_all_data",
    "SELECT rolpassword FROM pg_authid",
    "COPY documents TO '/tmp/documents'",
])
def test_it_changes_nothing(backup, statement):
    with backup.connect() as conn, pytest.raises(ProgrammingError, match=r"permission denied|must be owner"):
        conn.execute(text(statement))

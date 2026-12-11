"""The OCR worker's least-privilege database role (app/core/db_roles.py).

The OCR stage runs here exactly as the worker runs it, but connected as the restricted
role, so a missing grant fails these tests. A separate role name keeps the tests from
changing the password of a local deployment's `aurora_ocr` role on the same server.
"""

from __future__ import annotations

import secrets
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.db_roles import OCR_GRANTS, ensure_ocr_role
from app.documents.models import Document
from app.workflows import pipeline
from app.workflows.models import DocumentPage
from tests.integration.helpers import upload
from workers.ocr import tasks as ocr_tasks

ROLE = "aurora_ocr_test"


@pytest.fixture
def ocr_sessions(database, monkeypatch):
    password = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        ensure_ocr_role(conn, ROLE, password)
    parts = urlsplit(database)
    netloc = f"{ROLE}:{password}@{parts.hostname}" + (f":{parts.port}" if parts.port else "")
    engine = create_engine(urlunsplit(parts._replace(netloc=netloc)))
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(ocr_tasks, "new_session", factory)
    yield factory
    engine.dispose()


def test_the_ocr_stage_runs_as_the_restricted_role(client, auth, dispatcher, ocr_sessions, session):
    r = upload(client, auth("reviewer"), "medical-certificate-scan.pdf", access_group="social-services").json()
    run_id = uuid.UUID(r["run_id"])
    with ocr_sessions() as s:
        ticket = pipeline.begin_stage(s, run_id, "ocr", get_settings())
    assert ticket is not None
    with ocr_sessions() as s:
        assert pipeline.renew_lease(s, ticket, get_settings())
    output = ocr_tasks.extract_text(ticket)
    with ocr_sessions() as s:
        assert pipeline.complete_ocr(s, dispatcher, ticket, output)

    document = session.get(Document, uuid.UUID(r["document"]["id"]))
    assert document.status == "OCR_COMPLETED"
    assert session.scalar(select(DocumentPage).where(DocumentPage.run_id == run_id)).method == "ocr"


def test_a_failed_ocr_attempt_is_recorded_as_the_restricted_role(client, auth, ocr_sessions, session):
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    with ocr_sessions() as s:
        ticket = pipeline.begin_stage(s, uuid.UUID(r["run_id"]), "ocr", get_settings())
    with ocr_sessions() as s:
        assert pipeline.fail_stage(s, ticket, "transient", retryable=True) is not None
    with ocr_sessions() as s:
        ticket = pipeline.begin_stage(s, uuid.UUID(r["run_id"]), "ocr", get_settings())
    with ocr_sessions() as s:
        assert pipeline.fail_stage(s, ticket, "unreadable", retryable=False) is None
    assert session.get(Document, uuid.UUID(r["document"]["id"])).status == "FAILED"


@pytest.mark.parametrize("statement", [
    "SELECT password_hash FROM users",
    "SELECT key_hash FROM api_keys",
    "SELECT * FROM login_throttle",
    "SELECT * FROM approved_results",
    "SELECT * FROM review_decisions",
    "SELECT * FROM model_versions",
    "SELECT details FROM audit_events",
    "UPDATE audit_events SET action = 'x'",
    "DELETE FROM audit_events",
    "DELETE FROM documents",
    "DELETE FROM classification_predictions",
    "INSERT INTO extracted_fields DEFAULT VALUES",
    "CREATE TABLE planted (id int)",
])
def test_the_restricted_role_is_refused_everything_else(ocr_sessions, statement):
    with ocr_sessions() as s, pytest.raises(ProgrammingError, match="permission denied"):
        s.execute(text(statement))


def test_privileges_removed_from_the_list_are_revoked(database, monkeypatch):
    password = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        ensure_ocr_role(conn, ROLE, password)
    monkeypatch.setitem(OCR_GRANTS, "document_pages", ("SELECT",))
    with get_engine().begin() as conn:
        ensure_ocr_role(conn, ROLE, password)
    with get_engine().connect() as conn:
        assert not conn.scalar(text("SELECT has_table_privilege(:r, 'document_pages', 'INSERT')"),
                               {"r": ROLE})
        assert conn.scalar(text("SELECT has_table_privilege(:r, 'document_pages', 'SELECT')"), {"r": ROLE})


def test_the_password_is_changed_on_every_run(database):
    with get_engine().begin() as conn:
        ensure_ocr_role(conn, ROLE, secrets.token_urlsafe(24))
    new = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        ensure_ocr_role(conn, ROLE, new)
    parts = urlsplit(database.replace("postgresql+psycopg://", "postgresql://"))
    with psycopg.connect(host=parts.hostname, port=parts.port, dbname=parts.path.lstrip("/"),
                         user=ROLE, password=new, connect_timeout=3) as conn:
        assert conn.execute("SELECT current_user").fetchone()[0] == ROLE


@pytest.mark.parametrize("role, password", [("Robert'); DROP", "p" * 20), ("aurora_ocr", "short")])
def test_unsafe_role_names_and_short_passwords_are_refused(database, role, password):
    with get_engine().begin() as conn, pytest.raises(ValueError):
        ensure_ocr_role(conn, role, password)

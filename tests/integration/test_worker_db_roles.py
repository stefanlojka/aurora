"""The workers' least-privilege database roles (app/core/db_roles.py).

Each worker's stages run here exactly as the worker runs them, but connected as its restricted
role, so a missing grant fails these tests. Separate role names keep the tests from
changing the passwords of a local deployment's roles on the same server.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

import psycopg
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import ProgrammingError

from app.core import db_roles
from app.core.config import Settings, get_settings
from app.core.db import get_engine, utcnow
from app.core.db_roles import OCR_GRANTS, ensure_role
from app.documents.models import Document
from app.workflows import processing, retention
from app.workflows.models import (
    ApprovedResult,
    DocumentPage,
    ExtractedField,
    ResultChange,
    ReviewDecision,
    StageExecution,
    TypeReading,
)
from tests.integration.helpers import connected_as, process, run_ocr, upload
from workers.inference import tasks as inference_tasks
from workers.ocr import tasks as ocr_tasks

ROLE = "aurora_ocr_test"


@pytest.fixture
def ocr_sessions(database, monkeypatch):
    with connected_as(database, ROLE, OCR_GRANTS) as factory:
        monkeypatch.setattr(ocr_tasks, "new_session", factory)
        yield factory


def _worker_grants(role: str, **settings) -> db_roles.Grants:
    """The grants `init` gives a worker's role under these settings."""
    configured = Settings(_env_file=None, profile="test", **settings)
    return {name: grants for name, _, grants in db_roles.service_roles(configured)}[role]


@pytest.fixture
def inference_sessions(database, monkeypatch):
    grants = _worker_grants("aurora_inference")
    with connected_as(database, "aurora_inference_test", grants) as factory:
        monkeypatch.setattr(inference_tasks, "new_session", factory)
        yield factory


def test_the_ocr_stage_runs_as_the_restricted_role(client, auth, ocr_sessions, session):
    r = upload(client, auth("reviewer"), "medical-certificate-scan.pdf", access_group="social-services").json()
    run_id = uuid.UUID(r["run_id"])
    with ocr_sessions() as s:
        ticket = processing.begin_stage(s, run_id, "ocr", get_settings())
    assert ticket is not None
    with ocr_sessions() as s:
        assert processing.renew_lease(s, ticket, get_settings())
    output = ocr_tasks.extract_text(ticket)
    with ocr_sessions() as s:
        assert processing.complete_ocr(s, ticket, output)

    document = session.get(Document, uuid.UUID(r["document"]["id"]))
    assert document.status == "OCR_COMPLETED"
    assert session.scalar(select(DocumentPage).where(DocumentPage.run_id == run_id)).method == "ocr"


def test_a_failed_ocr_attempt_is_recorded_as_the_restricted_role(client, auth, ocr_sessions, session):
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    with ocr_sessions() as s:
        ticket = processing.begin_stage(s, uuid.UUID(r["run_id"]), "ocr", get_settings())
    with ocr_sessions() as s:
        assert processing.fail_stage(s, ticket, "transient", retryable=True) is not None
    with ocr_sessions() as s:
        ticket = processing.begin_stage(s, uuid.UUID(r["run_id"]), "ocr", get_settings())
    with ocr_sessions() as s:
        assert processing.fail_stage(s, ticket, "unreadable", retryable=False) is None
    assert session.get(Document, uuid.UUID(r["document"]["id"])).status == "FAILED"


def _run_inference(factory, run_id: str, settings=None, change=None) -> bool:
    """The inference stage as the worker runs it; `change` may edit the prediction."""
    settings = settings or get_settings()
    with factory() as s:
        ticket = processing.begin_stage(s, uuid.UUID(run_id), "inference", settings)
    assert ticket is not None
    with factory() as s:
        assert processing.renew_lease(s, ticket, settings)
    output = inference_tasks.predict(ticket)
    if change:
        change(output)
    with factory() as s:
        return processing.complete_inference(s, settings, ticket, output)


def test_the_inference_stage_runs_as_the_restricted_role(
        client, auth, production_model, inference_sessions, session):
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    run_ocr(r["run_id"])
    assert _run_inference(inference_sessions, r["run_id"])
    assert session.get(Document, uuid.UUID(r["document"]["id"])).status == "IN_REVIEW"
    assert session.scalar(select(func.count()).select_from(ExtractedField)) > 0


def test_a_failed_inference_attempt_is_recorded_as_the_restricted_role(
        client, auth, inference_sessions, session):
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    run_ocr(r["run_id"])
    with inference_sessions() as s:
        ticket = processing.begin_stage(s, uuid.UUID(r["run_id"]), "inference", get_settings())
    with inference_sessions() as s:
        assert processing.fail_stage(s, ticket, "broken", retryable=False) is None
    assert session.get(Document, uuid.UUID(r["document"]["id"])).status == "FAILED"


def _certain(output) -> None:
    """A prediction nothing about which needs review."""
    output.classification.confidence = 1.0
    for f in output.fields:
        f.confidence = 1.0


def test_auto_approval_works_only_with_the_grants_its_setting_adds(
        client, auth, database, production_model, inference_sessions, session, monkeypatch):
    on = get_settings().model_copy(update={"auto_approve_straight_through": True})
    r = upload(client, auth("reviewer"), "contract-service-agreement.pdf").json()
    run_ocr(r["run_id"])
    with pytest.raises(ProgrammingError, match="permission denied"):
        _run_inference(inference_sessions, r["run_id"], on, _certain)
    assert session.scalar(select(func.count()).select_from(ApprovedResult)) == 0

    # With the setting's grants, the next attempt on the same document succeeds.
    with connected_as(database, "aurora_inference_test",
                      _worker_grants("aurora_inference", auto_approve_straight_through=True)) as factory:
        monkeypatch.setattr(inference_tasks, "new_session", factory)
        session.execute(update(StageExecution).values(locked_until=utcnow() - timedelta(minutes=1)))
        session.commit()
        assert _run_inference(factory, r["run_id"], on, _certain)
    assert session.scalar(select(ApprovedResult.approval_mode)) == "auto"
    assert session.scalar(select(ResultChange.kind)) == "approved"
    assert session.scalar(select(func.count()).select_from(TypeReading)) == 0  # decided


def test_stuck_runs_are_recovered_as_the_maintenance_role(
        client, auth, maintenance_sessions, session):
    retried = upload(client, auth("reviewer"), "invoice-digital.pdf").json()["run_id"]
    given_up = upload(client, auth("reviewer"), "contract-service-agreement.pdf").json()["run_id"]
    for run_id in (retried, given_up):
        with maintenance_sessions() as s:  # the same grants a stage needs
            assert processing.begin_stage(s, uuid.UUID(run_id), "ocr", get_settings())
    session.execute(update(StageExecution).values(locked_until=utcnow() - timedelta(minutes=1)))
    session.execute(update(StageExecution).where(StageExecution.run_id == uuid.UUID(given_up))
                    .values(attempts=StageExecution.max_attempts))
    session.commit()
    with maintenance_sessions() as s:
        counts = processing.reconcile(s, get_settings())
    assert (counts["expired_leases"], counts["failed"]) == (1, 1)


def test_expired_documents_are_deleted_as_the_maintenance_role(
        client, auth, production_model, maintenance_sessions, session, storage):
    r = upload(client, auth("admin"), "contract-service-agreement.pdf").json()
    process(r["run_id"])
    document_id = uuid.UUID(r["document"]["id"])
    r = client.post(f"/api/v1/documents/{document_id}/review/reject", headers=auth("admin"),
                    json={"reason": "a reason that names Someone"})
    assert r.status_code == 200, r.text
    session.execute(update(Document).values(created_at=utcnow() - timedelta(days=40)))
    session.commit()
    result = retention.purge_expired(maintenance_sessions, storage, 30)
    assert (result.deleted, result.failed) == (1, 0)
    session.expire_all()
    assert session.get(Document, document_id).deleted_at is not None
    for model in (DocumentPage, ExtractedField, TypeReading):
        assert session.scalar(select(func.count()).select_from(model)) == 0
    assert session.scalar(select(ReviewDecision.comment)) is None


@pytest.mark.parametrize("statement", [
    "SELECT password_hash FROM users",
    "SELECT key_hash FROM api_keys",
    "SELECT * FROM login_throttle",
    "SELECT * FROM ended_sessions",
    "SELECT details FROM audit_events",
    "UPDATE audit_events SET action = 'x'",
    "DELETE FROM audit_events",
    "DELETE FROM documents",
    "UPDATE model_versions SET stage = 'production'",
    "CREATE TABLE planted (id int)",
])
@pytest.mark.parametrize("worker", ["inference_sessions", "maintenance_sessions"])
def test_no_worker_reaches_accounts_the_audit_trail_or_the_registry(request, worker, statement):
    factory = request.getfixturevalue(worker)
    with factory() as s, pytest.raises(ProgrammingError, match="permission denied"):
        s.execute(text(statement))


@pytest.mark.parametrize(("worker", "statement"), [
    ("inference_sessions", "SELECT * FROM approved_results"),
    ("inference_sessions", "INSERT INTO approved_results DEFAULT VALUES"),
    ("inference_sessions", "SELECT * FROM result_changes"),
    ("inference_sessions", "SELECT * FROM review_decisions"),
    ("inference_sessions", "SELECT * FROM pending_uploads"),
    ("inference_sessions", "UPDATE extracted_fields SET final_value = 'x'"),
    ("inference_sessions", "UPDATE document_pages SET text = 'x'"),
    ("maintenance_sessions", "INSERT INTO approved_results DEFAULT VALUES"),
    ("maintenance_sessions", "UPDATE approved_results SET amount_total = 1"),
    ("maintenance_sessions", "INSERT INTO result_changes DEFAULT VALUES"),
    ("maintenance_sessions", "DELETE FROM result_changes"),
    ("maintenance_sessions", "INSERT INTO pending_uploads DEFAULT VALUES"),
    ("maintenance_sessions", "UPDATE pending_uploads SET created_at = now()"),
    ("maintenance_sessions", "UPDATE review_decisions SET reviewer_label = 'x'"),
    ("maintenance_sessions", "SELECT * FROM model_versions"),
])
def test_each_worker_is_refused_what_its_job_does_not_need(request, worker, statement):
    factory = request.getfixturevalue(worker)
    with factory() as s, pytest.raises(ProgrammingError, match="permission denied"):
        s.execute(text(statement))


@pytest.mark.parametrize("statement", [
    "SELECT password_hash FROM users",
    "SELECT key_hash FROM api_keys",
    "SELECT * FROM login_throttle",
    "SELECT * FROM ended_sessions",
    "SELECT * FROM approved_results",
    "SELECT * FROM result_changes",
    "SELECT * FROM review_decisions",
    "SELECT * FROM pending_uploads",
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


def test_privileges_removed_from_the_list_are_revoked(database):
    password = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        ensure_role(conn, ROLE, password, OCR_GRANTS)
    with get_engine().begin() as conn:
        ensure_role(conn, ROLE, password, OCR_GRANTS | {"document_pages": ("SELECT",)})
    with get_engine().connect() as conn:
        assert not conn.scalar(text("SELECT has_table_privilege(:r, 'document_pages', 'INSERT')"),
                               {"r": ROLE})
        assert conn.scalar(text("SELECT has_table_privilege(:r, 'document_pages', 'SELECT')"), {"r": ROLE})


def test_the_password_is_changed_on_every_run(database):
    with get_engine().begin() as conn:
        ensure_role(conn, ROLE, secrets.token_urlsafe(24), OCR_GRANTS)
    new = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        ensure_role(conn, ROLE, new, OCR_GRANTS)
    parts = urlsplit(database.replace("postgresql+psycopg://", "postgresql://"))
    with psycopg.connect(host=parts.hostname, port=parts.port, dbname=parts.path.lstrip("/"),
                         user=ROLE, password=new, connect_timeout=3) as conn:
        assert conn.execute("SELECT current_user").fetchone()[0] == ROLE


@pytest.mark.parametrize("role, password", [("Robert'); DROP", "p" * 20), ("aurora_ocr", "short")])
def test_unsafe_role_names_and_short_passwords_are_refused(database, role, password):
    with get_engine().begin() as conn, pytest.raises(ValueError):
        ensure_role(conn, role, password, OCR_GRANTS)


@pytest.mark.parametrize("statement", [
    "UPDATE documents SET access_group = 'x'",
    "UPDATE documents SET storage_key = 'x'",
    "UPDATE documents SET sha256 = 'x'",
    "UPDATE documents SET current_run_id = NULL",
    "UPDATE documents SET document_type = 'invoice'",
    "UPDATE documents SET uploaded_by = NULL",
    "UPDATE processing_runs SET document_id = gen_random_uuid()",
    "UPDATE stage_executions SET run_id = gen_random_uuid()",
    "UPDATE stage_executions SET stage = 'x'",
])
@pytest.mark.parametrize("worker", ["ocr_sessions", "inference_sessions", "maintenance_sessions"])
def test_no_worker_moves_a_document_run_or_stage(request, worker, statement):
    factory = request.getfixturevalue(worker)
    with factory() as s, pytest.raises(ProgrammingError, match="permission denied"):
        s.execute(text(statement))


@pytest.mark.parametrize("statement", [
    "UPDATE documents SET deleted_at = now()",
    "UPDATE documents SET filename = 'x'",
    "UPDATE processing_runs SET routing = NULL",
])
def test_the_ocr_worker_neither_deletes_nor_routes(ocr_sessions, statement):
    with ocr_sessions() as s, pytest.raises(ProgrammingError, match="permission denied"):
        s.execute(text(statement))


def test_a_role_that_was_given_more_loses_it(database):
    password = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        ensure_role(conn, ROLE, password, OCR_GRANTS)
        conn.execute(text(f"ALTER ROLE {ROLE} SUPERUSER BYPASSRLS REPLICATION"))
        ensure_role(conn, ROLE, password, OCR_GRANTS)
        assert conn.execute(text("SELECT rolsuper, rolbypassrls, rolreplication FROM pg_roles "
                                 "WHERE rolname = :r"), {"r": ROLE}).one() == (False, False, False)

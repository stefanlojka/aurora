"""What happens while object storage or the database can't be reached."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.db import is_unreachable, utcnow
from app.core.queue import TASK_INFERENCE, TASK_OCR
from app.core.storage import ObjectStorage, StorageError, StorageUnreachable
from app.documents.models import Document
from app.workflows import processing
from app.workflows.models import ClassificationPrediction, ExtractedField, StageExecution
from tests.integration.helpers import run_inference, run_ocr, upload
from workers import common
from workers.inference import tasks as inference_tasks
from workers.ocr import tasks as ocr_tasks

pytestmark = pytest.mark.integration

NOWHERE = "127.0.0.1:9"  # nothing listens there: connections are refused
HOUR = timedelta(hours=1)


@pytest.fixture
def unreachable() -> ObjectStorage:
    return ObjectStorage(get_settings().model_copy(update={"s3_endpoint_url": f"http://{NOWHERE}"}))


@pytest.fixture
def sent(monkeypatch) -> list:
    """What the worker wrapper puts on the queue."""
    messages: list = []

    class Dispatcher:
        def dispatch(self, task, run_id, countdown=None):
            messages.append((task, run_id, countdown))

    monkeypatch.setattr(common, "CeleryDispatcher", Dispatcher)
    return messages


def _stage(session, run_id, name) -> StageExecution:
    session.expire_all()
    return session.scalar(select(StageExecution).where(
        StageExecution.run_id == uuid.UUID(run_id), StageExecution.stage == name))


def _document(session, body) -> Document:
    session.expire_all()
    return session.get(Document, uuid.UUID(body["document"]["id"]))


def _fail(session, run_id, outage_wait=HOUR, stage="ocr") -> float | None:
    ticket = processing.begin_stage(session, uuid.UUID(run_id), stage, get_settings())
    assert ticket is not None
    return processing.fail_stage(session, ticket, "storage", retryable=True, outage_wait=outage_wait)


# ---------------------------------------------------------------------------
# Object storage
# ---------------------------------------------------------------------------


def test_only_an_unreachable_storage_counts_as_an_outage(storage, unreachable):
    for call in (lambda: unreachable.get("b", "k"), lambda: unreachable.put("b", "k", b""),
                 lambda: unreachable.exists("b", "k"), lambda: unreachable.delete_prefix("b", "k")):
        with pytest.raises(StorageUnreachable):
            call()
    wrong_login = ObjectStorage(get_settings().model_copy(update={"s3_secret_key": "x" * 20}))
    for client, key in ((storage, "no/such/object"), (wrong_login, "any")):
        with pytest.raises(StorageError) as exc:
            client.get(storage.buckets.originals, key)
        assert not isinstance(exc.value, StorageUnreachable)


def test_a_document_waits_for_storage_beyond_its_three_attempts(client, auth, dispatcher, session):
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    delays = [_fail(session, body["run_id"]) for _ in range(8)]
    assert delays == [5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0]
    assert _document(session, body).status == "QUEUED"
    assert _stage(session, body["run_id"], "ocr").waiting_since is not None
    reasons = session.scalars(select(AuditEvent.details["reason"].astext).where(
        AuditEvent.action == "document.status_changed")).all()
    assert reasons.count("waiting for storage") == 8

    assert run_ocr(body["run_id"], dispatcher) is not None  # storage is back
    stage = _stage(session, body["run_id"], "ocr")
    assert (stage.status, stage.attempts, stage.waiting_since) == ("succeeded", 9, None)


def test_the_wait_for_storage_ends(client, auth, session):
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    assert _fail(session, body["run_id"]) == 5.0
    stage = _stage(session, body["run_id"], "ocr")
    stage.waiting_since = utcnow() - HOUR
    session.commit()
    assert _fail(session, body["run_id"]) is None
    document = _document(session, body)
    assert document.status == "FAILED"
    assert "storage unreachable for over 1:00:00" in document.failure_reason


def test_an_outage_leaves_the_attempts_for_other_errors(client, auth, session):
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    for _ in range(2):
        _fail(session, body["run_id"])
    assert _fail(session, body["run_id"], outage_wait=None) is not None
    assert _stage(session, body["run_id"], "ocr").waiting_since is None  # the outage is over
    assert _fail(session, body["run_id"], outage_wait=None) is not None
    assert _fail(session, body["run_id"], outage_wait=None) is None  # the third error
    assert _document(session, body).status == "FAILED"


def test_a_crash_ends_the_wait(client, auth, dispatcher, session):
    """A later outage gets its full time again."""
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    _fail(session, body["run_id"])
    assert processing.begin_stage(session, uuid.UUID(body["run_id"]), "ocr", get_settings())
    _stage(session, body["run_id"], "ocr").locked_until = utcnow() - timedelta(minutes=1)
    session.commit()
    assert processing.reconcile(session, dispatcher, get_settings())["expired_leases"] == 1
    assert _stage(session, body["run_id"], "ocr").waiting_since is None


@pytest.mark.parametrize(("minutes", "max_attempts"), [(60, 4), (0, 3)])
def test_the_ocr_worker_waits_for_storage(client, auth, session, unreachable, sent, monkeypatch,
                                          minutes, max_attempts):
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    settings = get_settings().model_copy(update={"storage_outage_wait_minutes": minutes})
    monkeypatch.setattr(common, "get_settings", lambda: settings)
    monkeypatch.setattr(ocr_tasks, "get_storage", lambda: unreachable)
    assert ocr_tasks.run_ocr(body["run_id"]) == "retry_scheduled"
    assert sent == [(TASK_OCR, body["run_id"], 5.0)]
    stage = _stage(session, body["run_id"], "ocr")
    assert stage.max_attempts == max_attempts
    assert (stage.waiting_since is not None) == (minutes > 0)


@pytest.mark.parametrize("model_loaded", [True, False])
def test_inference_waits_for_storage_instead_of_skipping_checks(
        client, auth, dispatcher, production_model, session, storage, unreachable, sent, monkeypatch,
        model_loaded):
    """Without the OCR artifact a result has no word confidences or boxes, so fields the OCR
    was unsure of wouldn't be flagged. An outage must not cause that."""
    monkeypatch.setattr(inference_tasks, "MODELS", inference_tasks.ModelCache())
    if model_loaded:
        inference_tasks.MODELS.get(production_model, storage)
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    run_ocr(body["run_id"], dispatcher)
    with monkeypatch.context() as outage:
        outage.setattr(inference_tasks, "get_storage", lambda: unreachable)
        assert inference_tasks.run_inference(body["run_id"]) == "retry_scheduled"
    assert sent == [(TASK_INFERENCE, body["run_id"], 5.0)]
    assert _stage(session, body["run_id"], "inference").waiting_since is not None
    assert session.scalars(select(ClassificationPrediction)).all() == []

    assert run_inference(body["run_id"]) is not None  # storage is back
    assert _document(session, body).status == "IN_REVIEW"
    assert any(f.bboxes for f in session.scalars(select(ExtractedField)))


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def _client_with_database(client, engine) -> TestClient:
    def broken_db():
        with Session(engine) as s:
            yield s

    client.app.dependency_overrides[get_db] = broken_db
    return TestClient(client.app, raise_server_exceptions=False)


def test_an_unreachable_database_is_a_503(client, auth, session):
    headers = auth("finance")
    engine = create_engine(f"postgresql+psycopg://someone:hidden-value@{NOWHERE}/aurora")
    r = upload(_client_with_database(client, engine), headers, "invoice-digital.pdf")
    assert (r.status_code, r.json()["error"]) == (503, "database_unavailable")
    assert r.headers["X-Request-ID"] == r.json()["request_id"]
    assert "hidden-value" not in r.text and NOWHERE.split(":")[0] not in r.text
    assert session.scalars(select(Document)).all() == []


def test_a_lost_connection_is_an_outage_and_a_slow_statement_is_not(database):
    engine = create_engine(database)
    with engine.connect() as conn, engine.connect() as other:
        pid = conn.scalar(text("SELECT pg_backend_pid()"))
        other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
        with pytest.raises(OperationalError) as lost:
            conn.execute(text("SELECT 1"))
        other.execute(text("SET statement_timeout = 20"))
        with pytest.raises(OperationalError) as slow:
            other.execute(text("SELECT pg_sleep(1)"))
    engine.dispose()
    assert is_unreachable(lost.value)
    assert not is_unreachable(slow.value)

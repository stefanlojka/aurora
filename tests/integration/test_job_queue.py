"""The job queue in PostgreSQL (docs/architecture/postgres-job-queue.md): stages become ready in
the transaction that makes them so, and workers take them with SKIP LOCKED."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, update

from app.core import db_roles
from app.core.config import get_settings
from app.core.db import get_session_factory, utcnow
from app.workflows import processing
from app.workflows.models import ProcessingRun, StageExecution
from tests.integration.helpers import connected_as, upload
from workers.ocr import tasks as ocr_tasks

pytestmark = pytest.mark.integration


def _plain(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


def new_run(client, auth) -> uuid.UUID:
    r = upload(client, auth("finance"), "invoice-digital.pdf",
               data=(Path(__file__).resolve().parents[2] / "samples" / "invoice-digital.pdf").read_bytes()
               + f"\n% {uuid.uuid4()}\n".encode())
    assert r.status_code == 202, r.text
    return uuid.UUID(r.json()["run_id"])


def stage(session, run_id: uuid.UUID, name: str) -> StageExecution:
    session.expire_all()
    return session.scalar(select(StageExecution).where(StageExecution.run_id == run_id,
                                                       StageExecution.stage == name))


def claim(name: str, factory=None) -> processing.StageTicket | None:
    with (factory or get_session_factory())() as s:
        return processing.claim_next(s, name, get_settings())


def finish_ocr(ticket, factory=None) -> None:
    output = ocr_tasks.extract_text(ticket)
    with (factory or get_session_factory())() as s:
        assert processing.complete_ocr(s, ticket, output)


def test_an_upload_makes_only_its_ocr_ready(client, auth, session):
    run_id = new_run(client, auth)
    assert stage(session, run_id, "ocr").available_at is not None
    assert stage(session, run_id, "inference").available_at is None


def test_the_stage_ready_longest_is_taken_first_and_only_once(client, auth, session):
    first, second = new_run(client, auth), new_run(client, auth)
    assert claim("ocr").run_id == first
    assert claim("ocr").run_id == second
    assert claim("ocr") is None
    row = stage(session, first, "ocr")
    assert (row.status, row.attempts, row.available_at) == ("running", 1, None)


def test_workers_taking_work_at_once_never_take_the_same_stage(client, auth):
    runs = {new_run(client, auth) for _ in range(8)}
    taken: list[uuid.UUID] = []
    start = threading.Barrier(4)

    def worker() -> None:
        start.wait()
        while (ticket := claim("ocr")) is not None:
            taken.append(ticket.run_id)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(taken) == sorted(runs)


def test_inference_is_ready_only_once_its_ocr_succeeded(client, auth, session):
    run_id = new_run(client, auth)
    assert claim("inference") is None
    finish_ocr(claim("ocr"))
    assert stage(session, run_id, "inference").available_at is not None
    ticket = claim("inference")
    assert (ticket.run_id, ticket.attempt) == (run_id, 1)


def test_a_retry_is_not_taken_before_its_delay(client, auth, session):
    run_id = new_run(client, auth)
    ticket = claim("ocr")
    with get_session_factory()() as s:
        delay = processing.fail_stage(s, ticket, "timeout", retryable=True)
    assert delay == 5
    ready = stage(session, run_id, "ocr").available_at
    assert timedelta(seconds=4) < ready - utcnow() <= timedelta(seconds=5)
    assert claim("ocr") is None

    session.execute(update(StageExecution).where(StageExecution.run_id == run_id)
                    .values(available_at=StageExecution.available_at - timedelta(seconds=6)))
    session.commit()
    assert (claim("ocr").run_id, stage(session, run_id, "ocr").attempts) == (run_id, 2)


def test_a_stage_of_a_deleted_document_is_taken_out_of_the_queue(client, auth, session):
    run_id = new_run(client, auth)
    document_id = session.get(ProcessingRun, run_id).document_id
    r = client.post(f"/api/v1/documents/{document_id}/delete", json={"reason": "test"},
                    headers=auth("admin"))
    assert r.status_code == 200, r.text
    later = new_run(client, auth)

    assert claim("ocr").run_id == later  # passed over the deleted one
    row = stage(session, run_id, "ocr")
    assert (row.status, row.attempts, row.available_at) == ("pending", 0, None)


def test_an_expired_lease_puts_the_stage_back_in_the_queue(client, auth, session):
    run_id = new_run(client, auth)
    claim("ocr")
    session.execute(update(StageExecution).where(StageExecution.run_id == run_id)
                    .values(locked_until=utcnow() - timedelta(seconds=1)))
    session.commit()
    with get_session_factory()() as s:
        assert processing.reconcile(s, get_settings())["expired_leases"] == 1
    ticket = claim("ocr")
    assert (ticket.run_id, ticket.attempt) == (run_id, 2)


def test_a_waiting_stage_left_out_of_the_queue_is_put_back(client, auth, session):
    """A stage made pending by an older version, or by hand, which has no `available_at`."""
    run_id = new_run(client, auth)
    session.execute(update(StageExecution).where(StageExecution.run_id == run_id)
                    .values(available_at=None, updated_at=utcnow() - timedelta(hours=1)))
    session.commit()
    assert claim("ocr") is None
    with get_session_factory()() as s:
        assert processing.reconcile(s, get_settings())["stale_pending"] == 1
    assert claim("ocr").run_id == run_id


def listener(database: str, channel: str) -> psycopg.Connection:
    conn = psycopg.connect(_plain(database), autocommit=True)
    conn.execute(f"LISTEN {channel}")
    return conn


def heard(conn: psycopg.Connection, seconds: float = 1.0) -> list[str]:
    return [n.channel for n in conn.notifies(timeout=seconds, stop_after=1)]


def test_workers_are_woken_only_when_the_ready_stage_is_committed(client, auth, database):
    with listener(database, "aurora_ocr") as ocr, listener(database, "aurora_inference") as inference:
        run_id = new_run(client, auth)
        assert heard(ocr) == ["aurora_ocr"]
        assert heard(inference, 0.2) == []

        with get_session_factory()() as s:
            row = stage(s, run_id, "ocr")
            processing.enqueue(s, row)
            s.flush()
            assert heard(ocr, 0.5) == []  # not before the commit
            s.rollback()
        assert heard(ocr, 0.5) == []  # nor after a rollback

        finish_ocr(claim("ocr"))
        assert heard(inference) == ["aurora_inference"]


def test_the_api_and_each_worker_use_the_queue_with_their_own_rights(client, auth, database,
                                                                      monkeypatch, maintenance_sessions,
                                                                      session):
    run_id = new_run(client, auth)  # the API's role makes the OCR ready
    with connected_as(database, "aurora_ocr_queue_test", db_roles.OCR_GRANTS) as ocr:
        monkeypatch.setattr(ocr_tasks, "new_session", ocr)
        ticket = claim("ocr", ocr)
        assert ticket.run_id == run_id
        finish_ocr(ticket, ocr)
    with connected_as(database, "aurora_inference_queue_test", db_roles.INFERENCE_GRANTS) as inference:
        ticket = claim("inference", inference)
        assert ticket.run_id == run_id
        session.execute(update(StageExecution).where(StageExecution.run_id == run_id,
                                                     StageExecution.stage == "inference")
                        .values(locked_until=utcnow() - timedelta(seconds=1)))
        session.commit()
    with maintenance_sessions() as s:
        assert processing.reconcile(s, get_settings())["expired_leases"] == 1
    assert stage(session, run_id, "inference").available_at is not None


def test_the_migration_queues_the_stages_that_were_waiting(database):
    url = database.rsplit("/", 1)[0] + "/aurora_queue_migration_test"
    admin = _plain(database)
    cfg = Config(str(Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"))
    cfg.attributes["database_url"] = url
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS aurora_queue_migration_test")
        conn.execute("CREATE DATABASE aurora_queue_migration_test")
    try:
        command.upgrade(cfg, "0009")
        with psycopg.connect(_plain(url)) as conn:
            for name, run_status, ocr_status in (("new", "queued", "pending"),
                                                 ("read", "running", "succeeded"),
                                                 ("failed", "failed", "pending")):
                conn.execute("""
                    WITH d AS (INSERT INTO documents (id, filename, content_type, size_bytes, sha256,
                                                      storage_key, access_group, status, source,
                                                      created_at, updated_at)
                               VALUES (gen_random_uuid(), %(name)s, 'application/pdf', 1, %(name)s, 'x',
                                       'finance', 'QUEUED', 'ui', now(), now()) RETURNING id),
                         r AS (INSERT INTO processing_runs (id, document_id, run_number, trigger, status,
                                                            pipeline_version, created_at)
                               SELECT gen_random_uuid(), id, 1, 'upload', %(run)s, '1', now() FROM d
                               RETURNING id)
                    INSERT INTO stage_executions (id, run_id, stage, status, attempts, max_attempts,
                                                  updated_at)
                    SELECT gen_random_uuid(), r.id, s.stage, s.status, 0, 3, now()
                    FROM r, (VALUES ('ocr', %(ocr)s), ('inference', 'pending')) AS s (stage, status)
                    """, {"name": name, "run": run_status, "ocr": ocr_status})
        command.upgrade(cfg, "head")
        with psycopg.connect(_plain(url)) as conn:
            ready = conn.execute("""
                SELECT d.filename || ' ' || s.stage FROM stage_executions s
                JOIN processing_runs r ON r.id = s.run_id JOIN documents d ON d.id = r.document_id
                WHERE s.available_at IS NOT NULL ORDER BY 1""").fetchall()
        assert [row[0] for row in ready] == ["new ocr", "read inference"]
        command.downgrade(cfg, "0009")
        command.upgrade(cfg, "head")
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute("DROP DATABASE aurora_queue_migration_test WITH (FORCE)")


def test_a_waiting_worker_is_woken_when_its_stage_is_queued(client, auth):
    """workers/common.py Notifications: the OCR worker hears an upload, the inference one doesn't."""
    from workers.common import Notifications

    ocr, inference = Notifications("ocr"), Notifications("inference")
    try:
        assert not ocr.wait(0.1) and not inference.wait(0.1)  # listening, nothing yet
        new_run(client, auth)
        assert ocr.wait(5)
        assert not inference.wait(0.5)
    finally:
        for listener in (ocr, inference):
            listener.connection.close()


def test_a_worker_that_cant_listen_still_polls(monkeypatch):
    """Without a connection it waits the time given, then looks in the queue anyway."""
    from workers import common

    monkeypatch.setattr(common.Notifications, "__init__", lambda self, stage: None)
    listener = common.Notifications("ocr")
    listener.channel, listener.url, listener.connection = "aurora_ocr", "postgresql://nobody@127.0.0.1:1/x", None
    started = time.monotonic()
    assert listener.wait(0.3) is False
    assert 0.3 <= time.monotonic() - started < 10

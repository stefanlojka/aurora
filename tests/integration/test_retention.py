"""Scheduled retention (app/workflows/retention.py): expired documents are deleted like an
admin deletion, others are kept, and 0 days turns it off. The files of replaced runs go too."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.audit.models import AuditEvent
from app.core.config import Settings, get_settings
from app.core.db import get_session_factory, utcnow
from app.core.db_roles import service_roles
from app.core.storage import StorageError, ocr_artifact_key, page_image_key, run_prefix
from app.documents.models import Document
from app.workflows import processing, retention
from app.workflows.models import DocumentPage, ExtractedField, ProcessingRun
from tests.integration.helpers import connected_as, process, upload
from workers.ocr import tasks as ocr_tasks

pytestmark = pytest.mark.integration


def _age(session, doc_id: str, days: int) -> None:
    session.execute(update(Document).where(Document.id == uuid.UUID(doc_id))
                    .values(created_at=utcnow() - timedelta(days=days)))
    session.commit()


def test_purge_deletes_only_expired_documents(client, auth, session, storage):
    old = upload(client, auth("admin"), "invoice-digital.pdf").json()["document"]["id"]
    new = upload(client, auth("admin"), "contract-service-agreement.pdf").json()["document"]["id"]
    _age(session, old, 40)

    assert retention.purge_expired(get_session_factory(), storage, 30, dry_run=True).expired == 1
    result = retention.purge_expired(get_session_factory(), storage, 30)
    assert (result.expired, result.deleted, result.failed) == (1, 1, 0)

    session.expire_all()
    assert session.get(Document, uuid.UUID(old)).deleted_at is not None
    assert session.get(Document, uuid.UUID(new)).deleted_at is None
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "document.deleted",
                                                    AuditEvent.resource_id == old))
    assert event is not None and event.details["reason"] == "retention policy (30 days)"
    # Idempotent: a second run finds nothing.
    assert retention.purge_expired(get_session_factory(), storage, 30).expired == 0


def test_zero_days_turns_retention_off(client, auth, session, storage):
    old = upload(client, auth("admin"), "invoice-digital.pdf").json()["document"]["id"]
    _age(session, old, 4000)
    assert retention.purge_expired(get_session_factory(), storage, 0).deleted == 0
    session.expire_all()
    assert session.get(Document, uuid.UUID(old)).deleted_at is None


@pytest.fixture
def maintenance_sessions(database):
    """Connected with exactly the rights of the maintenance worker."""
    grants = {name: grants for name, _, grants in service_roles(Settings(_env_file=None, profile="test"))}
    with connected_as(database, "aurora_maintenance_test", grants["aurora_maintenance"]) as factory:
        yield factory


def _files(storage, doc_id: str, run_id: str) -> list[str]:
    return list(storage.keys(storage.buckets.derived, run_prefix(doc_id, run_id)))


def _processed(client, auth, dispatcher, name="invoice-digital.pdf") -> tuple[str, str]:
    r = upload(client, auth("admin"), name).json()
    process(r["run_id"], dispatcher)
    return r["document"]["id"], r["run_id"]


def _reprocessed(client, auth, dispatcher, doc_id: str) -> str:
    r = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("admin"))
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    process(run_id, dispatcher)
    return run_id


def _replaced(session, run_id: str, days: int) -> None:
    """Make the run that replaced others look `days` days old."""
    session.execute(update(ProcessingRun).where(ProcessingRun.id == uuid.UUID(run_id))
                    .values(created_at=utcnow() - timedelta(days=days)))
    session.commit()


def test_only_the_files_of_replaced_runs_are_deleted(
        client, auth, dispatcher, production_model, maintenance_sessions, session, storage):
    doc_id, first = _processed(client, auth, dispatcher)
    second = _reprocessed(client, auth, dispatcher, doc_id)
    third = _reprocessed(client, auth, dispatcher, doc_id)
    _replaced(session, second, 31)  # the first run was replaced 31 days ago, the second 29
    _replaced(session, third, 29)
    before = len(_files(storage, doc_id, first))
    assert before == 2  # one page image and the OCR file

    planned = retention.remove_old_run_files(maintenance_sessions, storage, 30, dry_run=True)
    assert (planned.found, planned.cleaned) == (1, 0)
    assert len(_files(storage, doc_id, first)) == before

    result = retention.remove_old_run_files(maintenance_sessions, storage, 30)
    assert (result.found, result.cleaned, result.failed, result.objects) == (1, 1, 0, before)
    assert _files(storage, doc_id, first) == []
    assert len(_files(storage, doc_id, second)) == len(_files(storage, doc_id, third)) == before
    document = session.get(Document, uuid.UUID(doc_id))
    assert storage.exists(storage.buckets.originals, document.storage_key)
    # The old run stays traceable, and the document can still be viewed.
    for model in (DocumentPage, ExtractedField):
        assert session.scalar(select(model).where(model.run_id == uuid.UUID(first))) is not None
    assert client.get(f"/api/v1/documents/{doc_id}/pages/1/image", headers=auth("admin")).status_code == 200
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "document.run_files_deleted"))
    assert event.resource_id == doc_id and event.actor_type == "system"
    assert event.details == {"run_id": first, "objects_removed": before,
                             "reason": "replaced by a newer run more than 30 days ago"}
    assert retention.remove_old_run_files(maintenance_sessions, storage, 30).found == 0


def test_a_published_results_files_stay_until_a_new_result_replaces_it(
        client, auth, dispatcher, production_model, maintenance_sessions, session, storage):
    doc_id, first = _processed(client, auth, dispatcher, "contract-service-agreement.pdf")

    def approve():
        fields = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("admin")).json()["fields"]
        for field in (f for f in fields if f["review_reasons"]):
            r = client.post(f"/api/v1/documents/{doc_id}/review/fields/{field['id']}",
                            headers=auth("admin"), json={"action": "confirm"})
            assert r.status_code == 200, r.text
        r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("admin"), json={})
        assert r.status_code == 200, r.text

    approve()
    _replaced(session, _reprocessed(client, auth, dispatcher, doc_id), 40)
    assert retention.remove_old_run_files(maintenance_sessions, storage, 30).found == 0
    approve()
    assert retention.remove_old_run_files(maintenance_sessions, storage, 30).cleaned == 1
    assert _files(storage, doc_id, first) == []


def test_zero_days_keeps_the_files_of_replaced_runs(
        client, auth, dispatcher, production_model, maintenance_sessions, session, storage):
    doc_id, first = _processed(client, auth, dispatcher)
    _replaced(session, _reprocessed(client, auth, dispatcher, doc_id), 400)
    assert retention.remove_old_run_files(maintenance_sessions, storage, 0).found == 0
    assert _files(storage, doc_id, first)


def test_files_stored_while_their_document_was_deleted_are_removed(
        client, auth, dispatcher, maintenance_sessions, session, storage, monkeypatch):
    """The OCR worker can't delete files, so the cleanup removes what it stored too late."""
    r = upload(client, auth("admin"), "invoice-digital.pdf").json()
    doc_id, extract = r["document"]["id"], ocr_tasks.ocr.extract

    def deleted_meanwhile(*args, **kwargs):
        deleted = client.delete(f"/api/v1/documents/{doc_id}?reason=wrong+file", headers=auth("admin"))
        assert deleted.status_code < 300, deleted.text
        return extract(*args, **kwargs)

    monkeypatch.setattr(ocr_tasks.ocr, "extract", deleted_meanwhile)
    with get_session_factory()() as s:
        ticket = processing.begin_stage(s, uuid.UUID(r["run_id"]), "ocr", get_settings())
    ocr_tasks.extract_text(ticket)
    assert _files(storage, doc_id, r["run_id"])

    # Also when the files of replaced runs are kept.
    assert retention.remove_old_run_files(maintenance_sessions, storage, 0).cleaned == 1
    assert _files(storage, doc_id, r["run_id"]) == []


def test_files_the_database_does_not_know_are_kept(maintenance_sessions, storage):
    """After losing the database, the stored files may be all there is."""
    # Other tests leave such files in the bucket.
    others = retention.remove_old_run_files(maintenance_sessions, storage, 1, dry_run=True).unknown
    key = page_image_key(str(uuid.uuid4()), str(uuid.uuid4()), 1)
    storage.put(storage.buckets.derived, key, b"image")
    try:
        result = retention.remove_old_run_files(maintenance_sessions, storage, 1)
        assert (result.found, result.unknown) == (0, others + 1)
        assert storage.exists(storage.buckets.derived, key)
    finally:
        storage.delete_prefix(storage.buckets.derived, key)


def test_a_failed_cleanup_is_finished_by_the_next_one(
        client, auth, dispatcher, production_model, maintenance_sessions, session, storage, monkeypatch):
    replaced = []
    for name in ("invoice-digital.pdf", "contract-service-agreement.pdf"):
        doc_id, run_id = _processed(client, auth, dispatcher, name)
        _replaced(session, _reprocessed(client, auth, dispatcher, doc_id), 40)
        replaced.append((doc_id, run_id))
    broken, delete_prefix = replaced[0][0], storage.delete_prefix

    def fails_once(bucket, prefix):
        if broken in prefix:
            raise StorageError("unavailable")
        return delete_prefix(bucket, prefix)

    with monkeypatch.context() as m:
        m.setattr(storage, "delete_prefix", fails_once)
        result = retention.remove_old_run_files(maintenance_sessions, storage, 30)
    assert (result.cleaned, result.failed) == (1, 1)
    assert storage.exists(storage.buckets.derived, ocr_artifact_key(*replaced[0]))
    assert retention.remove_old_run_files(maintenance_sessions, storage, 30).cleaned == 1
    assert not any(_files(storage, *run) for run in replaced)

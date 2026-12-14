"""A stored file always has either its document or its announcement in `pending_uploads`, so a
failed upload can be cleaned up later without ever touching a document's file."""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import cli
from app.audit.models import AuditEvent
from app.core.db import get_engine, new_id, utcnow
from app.core.storage import ObjectStorage, StorageUnreachable, original_key
from app.documents import uploads
from app.documents.models import Document, PendingUpload
from tests.integration.helpers import upload

pytestmark = pytest.mark.integration


@pytest.fixture
def stored(storage):
    """Document ids of the originals stored since the test began."""
    def ids() -> set[uuid.UUID]:
        keys = storage.keys(storage.buckets.originals, "documents/")
        return {uuid.UUID(key.split("/")[1]) for key in keys}

    before = ids()
    return lambda: ids() - before


@pytest.fixture
def state(session, stored):
    """(documents, announcements, stored files), each as document ids."""
    def read():
        session.rollback()
        return (set(session.scalars(select(Document.id))),
                set(session.scalars(select(PendingUpload.document_id))), stored())
    return read


def _connection_lost() -> OperationalError:
    return OperationalError("statement", {}, Exception("connection lost"))


def _lose_connection(patch, when: str) -> None:
    flush, commit, put = Session.flush, Session.commit, ObjectStorage.put

    def losing_flush(self, *args, **kwargs):
        if any(isinstance(o, Document) for o in self.new):
            raise _connection_lost()
        return flush(self, *args, **kwargs)

    def losing_commit(self):
        if any(isinstance(o, Document) for o in self.identity_map.values()):
            if when == "after the commit":
                commit(self)
            raise _connection_lost()
        return commit(self)

    def losing_put(self, *args, **kwargs):
        put(self, *args, **kwargs)
        raise StorageUnreachable("no answer")

    if when == "while the record is written":
        patch.setattr(Session, "flush", losing_flush)
    elif when == "after the file is stored":
        patch.setattr(ObjectStorage, "put", losing_put)
    else:
        patch.setattr(Session, "commit", losing_commit)


def test_a_finished_upload_leaves_no_announcement(client, auth, state):
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    document = {uuid.UUID(body["document"]["id"])}
    assert state() == (document, set(), document)


@pytest.mark.parametrize("when", [
    "while the record is written", "during the commit", "after the file is stored"])
def test_a_failed_upload_leaves_its_announcement(client, auth, state, monkeypatch, when):
    headers = auth("finance")
    with monkeypatch.context() as patch:
        _lose_connection(patch, when)
        assert upload(client, headers, "invoice-digital.pdf").status_code == 503
    documents, announced, files = state()
    assert documents == set()
    assert len(announced) == 1
    assert files == announced

    # Trying again works and doesn't hide the first file.
    again = upload(client, headers, "invoice-digital.pdf")
    assert again.status_code == 202
    document = {uuid.UUID(again.json()["document"]["id"])}
    assert state() == (document, announced, document | announced)


def test_a_document_saved_without_an_answer_has_no_announcement(client, auth, state, monkeypatch):
    """The upload reports an error, but the document exists: its file must not look abandoned."""
    headers = auth("finance")
    with monkeypatch.context() as patch:
        _lose_connection(patch, "after the commit")
        assert upload(client, headers, "invoice-digital.pdf").status_code == 503
    documents, announced, files = state()
    assert len(documents) == 1
    assert (announced, files) == (set(), documents)
    assert upload(client, headers, "invoice-digital.pdf").status_code == 409


def test_nothing_is_stored_without_an_announcement(client, auth, state, monkeypatch):
    headers = auth("finance")

    def no_database(self):
        raise _connection_lost()

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", no_database)
        assert upload(client, headers, "invoice-digital.pdf").status_code == 503
    assert state() == (set(), set(), set())


def _while_storing(patch, action, *, before: bool = False) -> None:
    """Run `action(document id)` when the file has been stored (or just before), and then let the
    upload go on."""
    put = ObjectStorage.put

    def put_then(self, bucket, key, *args, **kwargs):
        document_id = uuid.UUID(key.split("/")[1])
        if before:
            action(document_id)
        put(self, bucket, key, *args, **kwargs)
        if not before:
            action(document_id)

    patch.setattr(ObjectStorage, "put", put_then)


@pytest.mark.parametrize("storage_fails", [False, True])
def test_the_second_of_two_equal_uploads_cleans_up(
        client, auth, session, state, monkeypatch, storage_fails):
    headers = auth("finance")
    first = upload(client, headers, "invoice-digital.pdf").json()["document"]["id"]
    winner = session.get(Document, uuid.UUID(first))
    values = {c.name: getattr(winner, c.name) for c in Document.__table__.columns}
    winner.sha256 = "0" * 64  # the same file can be uploaded again
    session.commit()
    other = new_id()

    def other_upload_wins(_document_id):
        session.add(Document(**values | {"id": other, "current_run_id": None}))
        session.commit()

    def no_storage(self, bucket, prefix):
        raise StorageUnreachable("no answer")

    with monkeypatch.context() as patch:
        _while_storing(patch, other_upload_wins)
        if storage_fails:
            patch.setattr(ObjectStorage, "delete_prefix", no_storage)
        r = upload(client, headers, "invoice-digital.pdf")
    assert (r.status_code, r.json()["error"]) == (409, "conflict")
    documents, announced, files = state()
    assert documents == {winner.id, other}
    assert len(announced) == (1 if storage_fails else 0)
    assert files == {winner.id} | announced


def test_no_transaction_is_open_while_the_file_is_stored(client, auth, session, monkeypatch):
    """A slow storage doesn't hold a database connection."""
    headers = auth("finance")
    open_transactions = []

    def count(_document_id):
        open_transactions.append(session.scalar(
            select(func.count()).select_from(text("pg_stat_activity"))
            .where(text("usename = 'aurora_api_test' AND state LIKE 'idle in transaction%'"))))

    with monkeypatch.context() as patch:
        _while_storing(patch, count)
        assert upload(client, headers, "invoice-digital.pdf").status_code == 202
    assert open_transactions == [0]


# -- the daily cleanup ---------------------------------------------------------

@pytest.fixture
def clean_up(maintenance_sessions, storage):
    return lambda **kwargs: uploads.remove_abandoned_uploads(maintenance_sessions, storage, **kwargs)


def _age(session, minutes: int, document_id: uuid.UUID | None = None) -> None:
    statement = update(PendingUpload).values(created_at=utcnow() - timedelta(minutes=minutes))
    if document_id:
        statement = statement.where(PendingUpload.document_id == document_id)
    session.execute(statement)
    session.commit()


def _announce(session, storage, *, minutes: int) -> uuid.UUID:
    """What a failed upload leaves."""
    document_id = new_id()
    session.add(PendingUpload(document_id=document_id, created_at=utcnow() - timedelta(minutes=minutes)))
    session.commit()
    storage.put(storage.buckets.originals, original_key(str(document_id), "0" * 64), b"file")
    return document_id


@pytest.mark.parametrize(("when", "document_exists"), [
    ("while the record is written", False), ("during the commit", False),
    ("after the file is stored", False), ("after the commit", True)])
def test_a_lost_connection_leaves_nothing_after_the_cleanup(
        client, auth, session, state, clean_up, monkeypatch, when, document_exists):
    with monkeypatch.context() as patch:
        _lose_connection(patch, when)
        assert upload(client, auth("finance"), "invoice-digital.pdf").status_code == 503
    _age(session, 61)
    result = clean_up()
    assert (result.cleaned, result.failed) == (0 if document_exists else 1, 0)
    documents, announced, files = state()
    assert len(documents) == document_exists
    assert (announced, files) == (set(), documents)


def test_only_old_announcements_are_cleaned_up(client, auth, session, storage, state, clean_up):
    document = uuid.UUID(upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"])
    old = _announce(session, storage, minutes=61)
    recent = _announce(session, storage, minutes=59)

    planned = clean_up(dry_run=True)
    assert (planned.found, planned.cleaned) == (1, 0)
    assert state() == ({document}, {old, recent}, {document, old, recent})

    result = clean_up()
    assert (result.found, result.cleaned, result.failed, result.objects) == (1, 1, 0, 1)
    assert state() == ({document}, {recent}, {document, recent})
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "upload.abandoned"))
    assert (event.resource_type, event.resource_id, event.actor_type) == ("upload", str(old), "system")
    assert event.details == {"objects_removed": 1}
    assert clean_up().found == 0


def test_an_announcement_never_costs_a_document_its_file(client, auth, session, state, clean_up):
    """Upload and cleanup rule this out. If it happens anyway, the document wins."""
    document = uuid.UUID(upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"])
    session.add(PendingUpload(document_id=document))
    session.commit()
    _age(session, 61)
    result = clean_up()
    assert (result.cleaned, result.objects) == (0, 0)
    assert state() == ({document}, set(), {document})


def test_unannounced_originals_are_counted_and_kept(client, auth, session, storage, state, clean_up):
    """After losing the database, the stored files may be all there is."""
    # Other tests leave such files in the bucket.
    others = clean_up().unknown
    stray = new_id()
    storage.put(storage.buckets.originals, original_key(str(stray), "0" * 64), b"file")
    try:
        # Neither an announced file nor a document's is unknown.
        _announce(session, storage, minutes=1)
        assert upload(client, auth("finance"), "invoice-digital.pdf").status_code == 202
        for dry_run in (True, False):
            result = clean_up(dry_run=dry_run)
            assert (result.found, result.unknown) == (0, others + 1)
        assert stray in state()[2]
    finally:
        storage.delete_prefix(storage.buckets.originals, f"documents/{stray}/")


@pytest.mark.parametrize("fails", ["storage", "commit"])
def test_an_interrupted_cleanup_is_finished_by_the_next_one(
        session, storage, state, clean_up, monkeypatch, fails):
    first, second = (_announce(session, storage, minutes=m) for m in (90, 80))
    delete_prefix, commit = ObjectStorage.delete_prefix, Session.commit
    commits = []

    def failing_delete(self, bucket, prefix):
        if str(first) in prefix:
            raise StorageUnreachable("no answer")
        return delete_prefix(self, bucket, prefix)

    def failing_commit(self):
        commits.append(self)
        if len(commits) == 1:
            raise _connection_lost()
        commit(self)

    with monkeypatch.context() as patch:
        if fails == "storage":
            patch.setattr(ObjectStorage, "delete_prefix", failing_delete)
        else:
            patch.setattr(Session, "commit", failing_commit)
        result = clean_up()
    assert (result.found, result.cleaned, result.failed) == (2, 1, 1)
    # Never the other way round: a file without its announcement would stay for good.
    assert state() == (set(), {first}, {first} if fails == "storage" else set())

    assert clean_up().cleaned == 1
    assert state() == (set(), set(), set())
    events = session.scalars(select(AuditEvent.resource_id).where(AuditEvent.action == "upload.abandoned"))
    assert sorted(events) == sorted([str(first), str(second)])


@pytest.mark.parametrize("before", [True, False])
def test_an_upload_overtaken_by_the_cleanup_saves_nothing(
        client, auth, session, state, clean_up, monkeypatch, before):
    """An upload that takes over an hour, for example because the computer slept."""
    headers, cleaned = auth("finance"), []

    def overtake(document_id):
        _age(session, 61, document_id)
        cleaned.append(clean_up().cleaned)

    with monkeypatch.context() as patch:
        _while_storing(patch, overtake, before=before)
        r = upload(client, headers, "invoice-digital.pdf")
    assert cleaned == [1]
    assert (r.status_code, r.json()["error"]) == (503, "upload_expired")
    assert state() == (set(), set(), set())
    assert upload(client, headers, "invoice-digital.pdf").status_code == 202


def _wait_until_blocked(role: str) -> None:
    waiting = text("SELECT count(*) FROM pg_stat_activity WHERE usename = :role AND wait_event_type = 'Lock'")
    deadline = time.monotonic() + 10
    while True:
        # Each time in a new transaction: PostgreSQL shows the same activity during a whole one.
        with get_engine().begin() as conn:
            if conn.scalar(waiting, {"role": role}):
                return
        assert time.monotonic() < deadline, f"{role} isn't waiting for a lock"
        time.sleep(0.05)


@pytest.mark.parametrize(("upload_succeeds", "cleaned"), [(True, 0), (False, 1)])
def test_the_cleanup_waits_for_an_upload_that_is_saving(
        client, auth, session, storage, state, clean_up, upload_succeeds, cleaned):
    template = session.get(Document, uuid.UUID(
        upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]))
    values = {c.name: getattr(template, c.name) for c in Document.__table__.columns}
    session.rollback()
    saving = _announce(session, storage, minutes=61)

    # As create_document does, without the commit.
    session.execute(delete(PendingUpload).where(PendingUpload.document_id == saving))
    session.add(Document(**values | {"id": saving, "sha256": "0" * 64, "current_run_id": None}))
    session.flush()
    with ThreadPoolExecutor(1) as pool:
        cleanup = pool.submit(clean_up)
        try:
            _wait_until_blocked("aurora_maintenance_test")
        finally:
            session.commit() if upload_succeeds else session.rollback()
        result = cleanup.result(timeout=30)
    assert (result.found, result.cleaned, result.failed) == (1, cleaned, 0)
    documents = {template.id} | ({saving} if upload_succeeds else set())
    assert state() == (documents, set(), documents)


def test_two_cleanups_at_once_record_one_event(session, storage, state, clean_up, maintenance_sessions):
    """Someone runs the command while the daily job is busy."""
    announced = _announce(session, storage, minutes=61)
    with maintenance_sessions() as first, ThreadPoolExecutor(1) as pool:
        assert uploads._remove_upload(first, storage, announced) == 1
        second = pool.submit(clean_up)
        try:
            _wait_until_blocked("aurora_maintenance_test")
        finally:
            first.commit()
        result = second.result(timeout=30)
    assert (result.found, result.cleaned, result.failed) == (1, 0, 0)
    assert state() == (set(), set(), set())
    assert session.scalar(select(func.count()).where(AuditEvent.action == "upload.abandoned")) == 1


def test_the_command_shows_and_cleans_up_failed_uploads(session, storage, state, capsys):
    announced = _announce(session, storage, minutes=61)
    assert cli.main(["remove-abandoned-uploads", "--dry-run"]) == 0
    assert "1 failed uploads would be cleaned up" in capsys.readouterr().out
    assert state()[1] == {announced}
    assert cli.main(["remove-abandoned-uploads"]) == 0
    assert "cleaned up 1 of 1 failed uploads (1 files)" in capsys.readouterr().out
    assert state() == (set(), set(), set())


def test_the_task_uses_the_workers_own_accounts(session, storage, state, maintenance_sessions, monkeypatch):
    from workers.maintenance import tasks

    _announce(session, storage, minutes=61)
    monkeypatch.setattr(tasks, "new_session", maintenance_sessions)
    result = tasks.remove_abandoned_uploads()
    assert (result["cleaned"], result["failed"]) == (1, 0)
    assert state() == (set(), set(), set())

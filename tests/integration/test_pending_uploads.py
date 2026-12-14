"""A stored file always has either its document or its announcement in `pending_uploads`, so a
failed upload can be found later without ever touching a document's file."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.db import new_id
from app.core.storage import ObjectStorage, StorageUnreachable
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


def _while_storing(patch, action) -> None:
    """Run `action(document id)` when the file has been stored, before the upload goes on."""
    put = ObjectStorage.put

    def put_then(self, bucket, key, *args, **kwargs):
        put(self, bucket, key, *args, **kwargs)
        action(uuid.UUID(key.split("/")[1]))

    patch.setattr(ObjectStorage, "put", put_then)


def test_an_upload_that_lost_its_announcement_saves_nothing(client, auth, session, state, monkeypatch):
    """The cleanup took a very slow upload for a failed one and removed the announcement."""
    headers = auth("finance")

    def clean_up(document_id):
        session.execute(delete(PendingUpload).where(PendingUpload.document_id == document_id))
        session.commit()

    with monkeypatch.context() as patch:
        _while_storing(patch, clean_up)
        r = upload(client, headers, "invoice-digital.pdf")
    assert (r.status_code, r.json()["error"]) == (503, "upload_expired")
    assert state() == (set(), set(), set())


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

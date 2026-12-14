"""Every way an approved result appears or disappears is recorded for connected systems.
Automatic approval is covered in test_worker_db_roles.py.
"""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.audit.service import SYSTEM
from app.core import db_roles
from app.core.db import get_session_factory, utcnow
from app.documents import service as documents
from app.documents.models import Document
from app.workflows import publishing, retention, review
from app.workflows.models import ApprovedResult, ProcessingRun, ResultChange
from tests.integration.helpers import connected_as, process, upload

pytestmark = pytest.mark.integration


@pytest.fixture
def in_review(client, auth, dispatcher, production_model):
    """Uploads a sample and decides its flagged fields, so that it can be approved."""
    def make(name: str = "invoice-digital.pdf") -> str:
        body = upload(client, auth("finance"), name).json()
        process(body["run_id"], dispatcher)
        decide_fields(client, auth, body["document"]["id"])
        return body["document"]["id"]
    return make


def decide_fields(client, auth, doc_id, who="finance"):
    fields = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth(who)).json()["fields"]
    for f in fields:
        if f["status"] == "pending" and f["review_reasons"]:
            r = client.post(f"/api/v1/documents/{doc_id}/review/fields/{f['id']}", headers=auth(who),
                            json={"action": "confirm" if f["value"] else "reject"})
            assert r.status_code == 200, r.text


def decide(client, auth, doc_id, decision, who="finance", **body):
    r = client.post(f"/api/v1/documents/{doc_id}/review/{decision}", headers=auth(who), json=body)
    assert r.status_code == 200, r.text


def changes(session) -> list[tuple]:
    session.rollback()  # see what others committed
    rows = session.execute(select(ResultChange.change, ResultChange.document_id, ResultChange.kind,
                                  ResultChange.reason).order_by(ResultChange.change))
    return [(r.change, str(r.document_id), r.kind, r.reason) for r in rows]


def withdrawals(session) -> list[tuple]:
    events = session.scalars(select(AuditEvent).where(AuditEvent.action == "results.withdraw"))
    return [(e.resource_id, e.details["reason"], e.details["change"], e.actor_label) for e in events]


def reprocess(client, auth, dispatcher, doc_id):
    run = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("finance")).json()
    process(run["id"], dispatcher)
    decide_fields(client, auth, doc_id)


def test_approval_replacement_and_rejection(client, auth, dispatcher, in_review, session):
    doc_id = in_review()
    assert changes(session) == []
    decide(client, auth, doc_id, "approve")
    assert changes(session) == [(1, doc_id, "approved", None)]
    # The change and the result carry the same time.
    assert session.scalar(select(ApprovedResult.created_at)) == session.scalar(select(ResultChange.changed_at))

    reprocess(client, auth, dispatcher, doc_id)
    assert changes(session) == [(1, doc_id, "approved", None)]  # still published during the new review
    decide(client, auth, doc_id, "approve")
    assert changes(session) == [(2, doc_id, "approved", None)]

    reprocess(client, auth, dispatcher, doc_id)
    decide(client, auth, doc_id, "reject", reason="Not a genuine invoice")
    assert changes(session) == [(3, doc_id, "withdrawn", "rejected")]
    assert withdrawals(session) == [(doc_id, "rejected", 3, "finance@aurora.example")]

    reprocess(client, auth, dispatcher, doc_id)
    decide(client, auth, doc_id, "approve")
    assert changes(session) == [(4, doc_id, "approved", None)]


def test_a_document_that_was_never_published_is_not_announced(client, auth, in_review, session):
    rejected, deleted = in_review(), in_review("invoice-supplier-b.pdf")
    decide(client, auth, rejected, "reject", reason="Not a genuine invoice")
    assert client.post(f"/api/v1/documents/{deleted}/delete", json={"reason": "test"}, headers=auth("admin")).status_code == 200
    assert changes(session) == []
    assert withdrawals(session) == []


def test_deletion_withdraws_the_result(client, auth, in_review, session):
    doc_id = in_review()
    decide(client, auth, doc_id, "approve")
    assert client.post(f"/api/v1/documents/{doc_id}/delete", json={"reason": "test"}, headers=auth("admin")).status_code == 200
    assert changes(session) == [(2, doc_id, "withdrawn", "deleted")]
    assert withdrawals(session) == [(doc_id, "deleted", 2, "admin@aurora.example")]


def test_deleting_a_rejected_document_keeps_the_first_reason(client, auth, dispatcher, in_review, session):
    doc_id = in_review()
    decide(client, auth, doc_id, "approve")
    reprocess(client, auth, dispatcher, doc_id)
    decide(client, auth, doc_id, "reject", reason="Not a genuine invoice")
    assert client.post(f"/api/v1/documents/{doc_id}/delete", json={"reason": "test"}, headers=auth("admin")).status_code == 200
    assert changes(session) == [(2, doc_id, "withdrawn", "rejected")]


def test_the_retention_period_withdraws_the_result(client, auth, in_review, session, storage, database):
    doc_id = in_review()
    decide(client, auth, doc_id, "approve")
    session.execute(update(Document).values(created_at=utcnow() - timedelta(days=31)))
    session.commit()
    with connected_as(database, "aurora_maintenance_test", db_roles.MAINTENANCE_GRANTS) as factory:
        assert retention.purge_expired(factory, storage, 30).deleted == 1
    assert changes(session) == [(2, doc_id, "withdrawn", "retention")]
    assert withdrawals(session) == [(doc_id, "retention", 2, "system")]


def test_a_failed_deletion_announces_nothing(client, auth, in_review, session, storage, monkeypatch):
    doc_id = in_review()
    decide(client, auth, doc_id, "approve")

    def fail(*_args, **_kwargs):
        raise RuntimeError("storage is down")
    monkeypatch.setattr(documents, "purge_document", fail)
    with get_session_factory()() as s, pytest.raises(RuntimeError):
        retention.delete_document(s, storage, SYSTEM, uuid.UUID(doc_id), "test")
    assert changes(session) == [(1, doc_id, "approved", None)]


def test_an_approval_that_is_saved_late_is_not_missed(client, auth, in_review, session):
    """Two approvals overlap. The second has to wait, so a client that polls in between can't be
    moved past the first."""
    slow, fast = in_review(), in_review("invoice-supplier-b.pdf")

    def poll(since=None):
        r = client.get("/api/v1/integration/v1/results", headers=auth("integration"),
                       params={"since": since} if since else {}).json()
        return [item["document_id"] for item in r["items"]], r["next_since"]

    document = session.get(Document, uuid.UUID(slow), with_for_update=True)
    run = session.get(ProcessingRun, document.current_run_id)
    review.approve_internal(session, document, run, SYSTEM, mode="human")
    session.flush()  # written, but not saved yet
    headers = auth("finance")
    other = threading.Thread(target=client.post, args=(f"/api/v1/documents/{fast}/review/approve",),
                             kwargs={"headers": headers, "json": {}})
    other.start()
    other.join(timeout=1)
    assert other.is_alive(), "the second approval didn't wait"
    seen, position = poll()
    assert seen == []
    session.commit()
    other.join(timeout=10)
    assert not other.is_alive()
    assert poll(position)[0] == [slow, fast]
    assert [c[:2] for c in changes(session)] == [(1, slow), (2, fast)]


def test_times_follow_the_numbers_when_a_clock_is_behind(client, auth, in_review, session, monkeypatch):
    """The inference worker, whose clock may differ from the API's, can approve too."""
    first, second = in_review(), in_review("invoice-supplier-b.pdf")
    decide(client, auth, first, "approve")
    monkeypatch.setattr(publishing, "utcnow", lambda: utcnow() - timedelta(minutes=5))
    decide(client, auth, second, "approve")
    times = session.scalars(select(ResultChange.changed_at).order_by(ResultChange.change)).all()
    assert times[0] < times[1]


def test_parallel_changes_get_numbers_and_times_in_the_same_order(client, auth, session):
    ids = []
    for n in range(12):
        data = b"%PDF-1.4 " + str(n).encode()
        document = Document(filename=f"{n}.pdf", content_type="application/pdf", size_bytes=len(data),
                            sha256=f"{n:064x}", storage_key=f"{n}", access_group="finance", status="APPROVED",
                            source="test")
        session.add(document)
        session.flush()
        ids.append(document.id)
    session.commit()
    errors = []

    def work(mine):
        try:
            for _ in range(5):
                for document_id in mine:
                    with get_session_factory()() as s:
                        publishing.record_approval(s, document_id)
                        s.commit()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(ids[i::4],)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    session.rollback()
    rows = session.execute(select(ResultChange.change, ResultChange.changed_at)
                           .order_by(ResultChange.change)).all()
    assert len(rows) == 12 and rows[-1].change == 60  # 12 documents, 5 changes each, none lost
    assert [r.changed_at for r in rows] == sorted({r.changed_at for r in rows})


@pytest.mark.parametrize(("kind", "reason"), [
    ("approved", "rejected"), ("withdrawn", None), ("withdrawn", "because"), ("other", None),
])
def test_the_database_refuses_an_unclear_change(client, auth, in_review, session, kind, reason):
    doc_id = in_review()
    with pytest.raises(IntegrityError):
        session.execute(text("INSERT INTO result_changes (document_id, change, kind, reason, changed_at) "
                             "VALUES (:d, 1, :k, :r, now())"), {"d": doc_id, "k": kind, "r": reason})


def test_the_migration_lists_the_results_published_today(client, auth, dispatcher, in_review, session):
    first, second, withdrawn = in_review(), in_review("invoice-supplier-b.pdf"), in_review("contract-unseen-layout.pdf")
    for doc_id in (first, second, withdrawn):
        decide(client, auth, doc_id, "approve")
    reprocess(client, auth, dispatcher, first)
    decide(client, auth, first, "approve")  # replaces its first result, so it comes last
    reprocess(client, auth, dispatcher, withdrawn)
    decide(client, auth, withdrawn, "reject", reason="Not a genuine contract")
    assert session.scalar(select(func.count()).select_from(ApprovedResult)) == 4
    session.rollback()

    backend = Path(__file__).resolve().parents[2] / "backend"
    migration = ScriptDirectory(str(backend / "migrations")).get_revision("0004").module
    session.execute(text("DELETE FROM result_changes"))
    session.execute(text(migration.LIST_PUBLISHED_RESULTS))
    session.commit()
    assert changes(session) == [(1, second, "approved", None), (2, first, "approved", None)]

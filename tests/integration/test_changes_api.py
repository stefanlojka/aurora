"""The list of changes that connected systems poll (docs/api/withdrawn-results.md)."""

from __future__ import annotations

import random
import threading

import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from tests.integration.helpers import process, sample, upload
from tests.integration.test_result_changes import decide, decide_fields, reprocess

pytestmark = pytest.mark.integration
CHANGES = "/api/v1/integration/v1/changes"


@pytest.fixture
def in_review(client, auth, production_model):
    """Uploads a document of its own for every `tag` and decides its flagged fields."""
    def make(tag: str = "", group: str = "finance") -> str:
        data = sample("invoice-digital.pdf") + f"\n% {tag}\n".encode()
        body = upload(client, auth("reviewer"), "invoice-digital.pdf", group, data).json()
        process(body["run_id"])
        decide_fields(client, auth, body["document"]["id"], who="reviewer")
        return body["document"]["id"]
    return make


def delete(client, auth, doc_id):
    assert client.post(f"/api/v1/documents/{doc_id}/delete", json={"reason": "test"}, headers=auth("admin")).status_code == 200


def get(client, auth, who="integration", **params):
    r = client.get(CHANGES, headers=auth(who), params=params)
    assert r.status_code == 200, r.text
    return r.json()


class ConnectedSystem:
    """A client that does only what the documentation asks of it."""

    def __init__(self, client, headers, limit):
        self.client, self.headers, self.limit = client, headers, limit
        self.after = 0
        self.copies: dict[str, dict] = {}

    def poll(self):
        more = True
        while more:
            r = self.client.get(CHANGES, headers=self.headers, params={"after": self.after, "limit": self.limit})
            assert r.status_code == 200, r.text
            body = r.json()
            for item in body["items"]:
                if item["type"] == "approved":
                    self.copies[item["document_id"]] = item["result"]
                else:
                    self.copies.pop(item["document_id"], None)
            self.after, more = body["next_after"], body["has_more"]


def published(client, auth) -> dict[str, dict]:
    r = client.get("/api/v1/integration/v1/results", headers=auth("integration"), params={"limit": 500})
    return {item["document_id"]: item for item in r.json()["items"]}


def test_approval_and_withdrawal_are_listed(client, auth, in_review):
    assert get(client, auth) == {"items": [], "next_after": 0, "has_more": False}
    doc_id = in_review()
    decide(client, auth, doc_id, "approve")
    body = get(client, auth)
    assert (body["next_after"], body["has_more"]) == (1, False)
    [item] = body["items"]
    assert (item["change"], item["type"], item["document_id"], item["reason"]) == (1, "approved", doc_id, None)
    assert item["result"] == published(client, auth)[doc_id]
    assert item["changed_at"] == item["result"]["approved_at"]

    assert get(client, auth, after=1) == {"items": [], "next_after": 1, "has_more": False}
    reprocess(client, auth, doc_id)
    assert get(client, auth, after=1)["items"] == []  # in review again, still published
    decide(client, auth, doc_id, "reject", reason="Belongs to Erik Svensson")
    [item] = get(client, auth, after=1)["items"]
    assert item.pop("changed_at")
    # Nothing but the code: the reviewer's words may name people.
    assert item == {"change": 2, "type": "withdrawn", "document_id": doc_id, "reason": "rejected", "result": None}


def test_a_deleted_document_is_listed_without_its_content(client, auth, in_review):
    doc_id = in_review()
    decide(client, auth, doc_id, "approve")
    delete(client, auth, doc_id)
    r = client.get(CHANGES, headers=auth("integration"))
    assert r.json()["items"][0]["reason"] == "deleted"
    assert "invoice-digital" not in r.text


def test_only_the_clients_groups_are_listed(client, auth, in_review):
    for group in ("finance", "social-services"):
        for what in ("kept", "deleted"):
            doc_id = in_review(f"{group} {what}", group)
            decide(client, auth, doc_id, "approve", who="reviewer")
            if what == "deleted":
                delete(client, auth, doc_id)
    # The integration client belongs to finance only. Deleted documents are held back too.
    assert [(i["change"], i["type"]) for i in get(client, auth)["items"]] == [(1, "approved"), (3, "withdrawn")]
    assert [i["change"] for i in get(client, auth, "admin")["items"]] == [1, 3, 4, 6]
    for who in ("reader", "reviewer"):
        assert client.get(CHANGES, headers=auth(who)).status_code == 403


def test_a_position_from_before_a_restore_is_refused(client, auth, in_review):
    decide(client, auth, in_review(), "approve")
    r = client.get(CHANGES, headers=auth("integration"), params={"after": 2})
    assert (r.status_code, r.json()["error"]) == (409, "unknown_position")
    assert "after=0" in r.json()["message"]
    for wrong in ("-1", "x", str(2**63)):
        assert client.get(CHANGES, headers=auth("integration"), params={"after": wrong}).status_code == 422


def test_reading_changes_is_audited(client, auth, in_review, session):
    doc_id = in_review()
    # Empty polls do not bloat the append-only audit log.
    assert get(client, auth)["items"] == []
    assert session.scalars(select(AuditEvent).where(AuditEvent.action == "results.export")).all() == []
    decide(client, auth, doc_id, "approve")
    get(client, auth)
    delete(client, auth, doc_id)
    get(client, auth, after=1)
    events = session.scalars(select(AuditEvent).where(AuditEvent.action == "results.export")
                             .order_by(AuditEvent.id)).all()
    assert [(e.actor_label, e.details) for e in events] == [
        ("erp@aurora.example", {"count": 1, "after": 0, "next_after": 1, "withdrawn": 0}),
        ("erp@aurora.example", {"count": 1, "after": 1, "next_after": 2, "withdrawn": 1}),
    ]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_polling_client_ends_up_with_exactly_the_published_results(client, auth, in_review, seed):
    """Documents are approved, processed again, rejected and deleted in a random order, while one
    client polls now and then and another only at the end."""
    choose = random.Random(seed)
    states = {in_review(str(n)): "review" for n in range(5)}
    often, late = (ConnectedSystem(client, auth("integration"), limit) for limit in (1, 2))
    done = set()
    for _ in range(25):
        # In the order they were made: sorted, the random ids would change the choices from run to run.
        doc_id = choose.choice(list(states))
        if states[doc_id] == "review":
            action = choose.choice(["approve", "approve", "reject", "delete"])
        else:
            action = choose.choice(["reprocess", "reprocess", "reprocess", "delete"])
        done.add(action)
        if action == "delete":
            delete(client, auth, doc_id)
            del states[doc_id]
            states[in_review(str(choose.random()))] = "review"
        elif action == "reprocess":
            reprocess(client, auth, doc_id)
            states[doc_id] = "review"
        else:
            decide(client, auth, doc_id, action, **({"reason": "test"} if action == "reject" else {}))
            states[doc_id] = "decided"
        if choose.random() < 0.4:
            often.poll()
            assert often.copies == published(client, auth)
    often.poll()
    late.poll()
    assert done == {"approve", "reject", "delete", "reprocess"}
    assert often.copies == late.copies == published(client, auth)


def test_a_client_polling_during_parallel_decisions_misses_nothing(client, auth, in_review):
    ids = [in_review(str(n)) for n in range(16)]
    auth("admin"), auth("finance")  # sign in before the threads start
    system = ConnectedSystem(client, auth("integration"), limit=3)
    errors, stop = [], threading.Event()

    def guarded(work, *args):
        try:
            work(*args)
        except Exception as exc:
            errors.append(exc)

    def decide_all(mine):
        for doc_id in mine:
            decide(client, auth, doc_id, "approve")
        for doc_id in mine[::2]:
            delete(client, auth, doc_id)

    def keep_polling():
        while not stop.is_set():
            system.poll()

    poller = threading.Thread(target=guarded, args=(keep_polling,))
    writers = [threading.Thread(target=guarded, args=(decide_all, ids[i::4])) for i in range(4)]
    for t in (poller, *writers):
        t.start()
    for t in writers:
        t.join()
    stop.set()
    poller.join()
    system.poll()
    assert errors == []
    assert len(system.copies) == 8
    assert system.copies == published(client, auth)


def test_the_newest_position_of_other_groups_is_not_shown(client, auth, in_review):
    for tag in ("a", "b"):
        doc_id = in_review(tag, "social-services")
        assert client.post(f"/api/v1/documents/{doc_id}/review/approve", json={}, headers=auth("reviewer")).status_code == 200
    answers = {client.get(CHANGES, headers=auth("integration"), params={"after": n}).status_code for n in (1, 2, 3)}
    assert answers == {409}  # whether or not another group has a change with this number

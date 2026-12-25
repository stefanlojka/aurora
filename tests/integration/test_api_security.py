"""Authentication and authorization at the HTTP boundary."""

import logging
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.audit import service as audit
from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.logging import JsonFormatter
from app.documents import service as documents
from tests.integration.helpers import run_ocr, upload

pytestmark = pytest.mark.integration


PROTECTED = [
    ("get", "/api/v1/documents"),
    ("get", f"/api/v1/documents/{uuid.uuid4()}"),
    ("post", "/api/v1/documents/search"),
    ("get", "/api/v1/review/queue"),
    ("get", "/api/v1/models"),
    ("get", "/api/v1/admin/users"),
    ("get", "/api/v1/admin/audit-events"),
    ("get", "/api/v1/integration/v1/results"),
    ("get", "/api/v1/integration/v1/changes"),
    ("get", "/api/v1/overview"),
    ("post", "/api/v1/auth/logout"),
]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_unauthenticated_requests_are_rejected(client, method, path):
    r = getattr(client, method)(path)
    assert r.status_code == 401
    assert r.json()["error"] == "unauthenticated"


def test_invalid_token_and_api_key_are_rejected(client):
    assert client.get("/api/v1/documents", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.get("/api/v1/integration/v1/results",
                      headers={"X-API-Key": "ak_deadbeef.wrong"}).status_code == 401


def test_failed_login_is_generic_and_audited(client, users, session):
    r = client.post("/api/v1/auth/token", json={"email": "reviewer@aurora.example", "password": "wrong-password"})
    unknown = client.post("/api/v1/auth/token", json={"email": "mistyped-secret-value", "password": "wrong-password"})
    assert r.status_code == unknown.status_code == 401
    assert r.json()["message"] == unknown.json()["message"]
    denied = session.scalars(select(AuditEvent).where(AuditEvent.action == "auth.login",
                                                      AuditEvent.outcome == "denied")).all()
    assert len(denied) == 2
    assert {e.actor_label for e in denied} == {"reviewer@aurora.example", "unknown"}
    assert all("mistyped-secret-value" not in str(e.actor_label) for e in denied)


def test_integration_clients_cannot_log_in_with_password(client, users):
    r = client.post("/api/v1/auth/token", json={"email": "erp@aurora.example", "password": "anything-long-enough"})
    assert r.status_code == 401


def test_role_permissions(client, auth):
    assert client.get("/api/v1/admin/users", headers=auth("reviewer")).status_code == 403
    assert client.get("/api/v1/admin/audit-events", headers=auth("reader")).status_code == 403
    assert client.get("/api/v1/admin/users", headers=auth("admin")).status_code == 200
    assert upload(client, auth("reader"), "invoice-digital.pdf").status_code == 403
    # Integration clients only see approved results, never raw documents.
    assert client.get("/api/v1/documents", headers=auth("integration")).status_code == 403
    assert client.get("/api/v1/integration/v1/results", headers=auth("integration")).status_code == 200
    assert client.get("/api/v1/integration/v1/results", headers=auth("reader")).status_code == 403


def test_document_level_access_is_enforced(client, auth):
    r = upload(client, auth("finance"), "invoice-digital.pdf", access_group="finance")
    assert r.status_code == 202, r.text
    doc_id = r.json()["document"]["id"]

    for who in ("finance", "reader", "admin"):
        assert client.get(f"/api/v1/documents/{doc_id}", headers=auth(who)).status_code == 200
    # Other groups cannot tell the document exists.
    for who in ("social", "nogroups"):
        for path in ("", "/results", "/history", "/pages", "/content"):
            r = client.get(f"/api/v1/documents/{doc_id}{path}", headers=auth(who))
            assert r.status_code == 404, (who, path, r.status_code)
        assert client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth(who)).status_code == 404
    listing = client.get("/api/v1/documents", headers=auth("social")).json()
    assert all(d["id"] != doc_id for d in listing["items"])


def test_users_cannot_upload_into_foreign_groups(client, auth):
    r = upload(client, auth("finance"), "invoice-digital.pdf", access_group="social-services")
    assert r.status_code == 403


def test_reader_cannot_review_or_delete(client, auth):
    doc_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    assert client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("reader"),
                       json={}).status_code == 403
    assert client.post(f"/api/v1/documents/{doc_id}/delete", json={"reason": "cleanup"}, headers=auth("reader")).status_code == 403
    assert client.post(f"/api/v1/documents/{doc_id}/delete", json={"reason": "cleanup"}, headers=auth("finance")).status_code == 403


def test_download_is_audited(client, auth, session):
    doc_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    r = client.get(f"/api/v1/documents/{doc_id}/content", headers=auth("reader"))
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert "attachment" in r.headers["content-disposition"]
    events = session.scalars(select(AuditEvent).where(AuditEvent.action == "document.download")).all()
    assert [e.actor_label for e in events] == ["reader@aurora.example"]


def test_reading_a_document_is_audited_once_for_each_person(client, auth, session):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    doc_id = r["document"]["id"]
    run_ocr(r["run_id"])
    paths = ("", "/results", "/history", "/pages", "/pages/1/image")
    # As a browser asks: all at once.
    with ThreadPoolExecutor(len(paths)) as pool:
        for who in ("reader", "admin", "reader"):
            answers = list(pool.map(
                lambda path, who=who: client.get(f"/api/v1/documents/{doc_id}{path}", headers=auth(who)), paths))
            assert [a.status_code for a in answers] == [200] * len(paths)
    assert client.get(f"/api/v1/documents/{doc_id}", headers=auth("social")).status_code == 404

    def views() -> list[str]:
        session.rollback()
        return sorted(e.actor_label for e in session.scalars(select(AuditEvent).where(
            AuditEvent.action == "document.view", AuditEvent.resource_id == doc_id)))

    assert views() == ["admin@aurora.example", "reader@aurora.example"]
    # Who looked at it isn't shown to everyone who may read it.
    events = client.get(f"/api/v1/documents/{doc_id}/history", headers=auth("reader")).json()["events"]
    assert events and all(e["action"] != "document.view" for e in events)


def test_the_view_is_recorded_again_later(client, auth, session, monkeypatch):
    doc_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    monkeypatch.setattr(audit, "VIEW_INTERVAL", timedelta(0))
    for _ in range(2):
        client.get(f"/api/v1/documents/{doc_id}", headers=auth("reader"))
    assert len(session.scalars(select(AuditEvent).where(AuditEvent.action == "document.view")).all()) == 2


def test_a_search_is_audited_with_what_it_showed_and_not_its_words(client, auth, session):
    doc_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    for words in ("invoice-digital", "nothing-has-this-name"):
        assert client.post("/api/v1/documents/search", json={"q": words}, headers=auth("reader")).status_code == 200
    [event] = session.scalars(select(AuditEvent).where(AuditEvent.action == "document.search")).all()
    assert event.details == {"documents": [doc_id]}


def test_security_headers_and_request_id(client):
    r = client.get("/health/live", headers={"X-Request-ID": "test-req-1"})
    assert r.headers["x-request-id"] == "test-req-1"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_failed_queries_do_not_log_their_values(session, caplog):
    """SQLAlchemy adds a statement's parameters to its errors: search texts, page texts, field values."""
    typed = "Invented Patient"  # not on the failing line: the traceback quotes that one
    with pytest.raises(DBAPIError) as failed:
        session.execute(text("SELECT 1/0 WHERE :typed <> ''"), {"typed": typed})
    with caplog.at_level(logging.ERROR):
        logging.getLogger("aurora.test").error("unhandled error", exc_info=failed.value)
    line = JsonFormatter("api").format(caplog.records[-1])
    assert "division by zero" in line
    assert typed not in line


def test_errors_do_not_leak_internals(client, auth, monkeypatch):
    headers = auth("reviewer")
    r = client.post("/api/v1/documents/search", json={"q": ["Invented Patient"]}, headers=headers)
    assert r.status_code == 422 and "Invented" not in r.text

    def fail(*_args, **_kwargs):
        raise RuntimeError("invented-detail in /srv/app")

    monkeypatch.setattr(documents, "list_documents", fail)
    r = TestClient(client.app, raise_server_exceptions=False).get("/api/v1/documents", headers=headers)
    assert (r.status_code, r.json()["error"]) == (500, "internal_error")
    assert "invented-detail" not in r.text and "Traceback" not in r.text


@pytest.mark.parametrize("path", [
    "/api/v1/documents?offset=99999999999999999999",
    "/api/v1/review/queue?offset=99999999999999999999",
    "/api/v1/admin/audit-events?offset=99999999999999999999",
    f"/api/v1/documents/{uuid.uuid4()}/pages/99999999999/image",
    f"/api/v1/documents/{uuid.uuid4()}/pages/0/image",
])
def test_a_number_the_database_cannot_hold_is_refused(client, auth, path):
    assert client.get(path, headers=auth("admin")).status_code == 422


def test_a_request_id_that_could_hold_anything_is_replaced(client):
    for sent, kept in (("ab.C-1_2", True), ("x" * 64, True), ("x" * 65, False),
                       ("somebody@example.org", False), ("a b", False)):
        shown = client.get("/health/live", headers={"X-Request-ID": sent}).headers["X-Request-ID"]
        assert (shown == sent) is kept
        assert kept or re.fullmatch("[0-9a-f]{32}", shown)


def test_an_unknown_method_makes_no_new_metric(client):
    for method in ("PLANTED1", "PLANTED2"):
        assert client.request(method, "/api/v1/documents").status_code == 405
    text = client.get("/metrics").text
    assert "PLANTED" not in text and 'method="OTHER"' in text


def test_an_internal_error_keeps_the_request_id_and_the_headers(client, auth, monkeypatch, caplog):
    def fail(*_args, **_kwargs):
        raise RuntimeError("boom")

    headers = auth("finance")
    monkeypatch.setattr("app.api.routers.documents.documents.list_documents", fail)
    r = client.get("/api/v1/documents", headers={
        **headers, "X-Request-ID": "trace-me", "Origin": get_settings().cors_origin_list[0]})
    assert (r.status_code, r.json()["error"], r.json()["request_id"]) == (500, "internal_error", "trace-me")
    assert r.headers["X-Request-ID"] == "trace-me"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Access-Control-Allow-Origin"] == get_settings().cors_origin_list[0]
    assert "boom" in caplog.text and "boom" not in r.text


def test_an_administrators_upload_goes_into_the_group_its_readers_have(client, auth):
    r = upload(client, auth("admin"), "invoice-digital.pdf", " Finance ")
    assert r.status_code == 202 and r.json()["document"]["access_group"] == "finance"
    assert client.get(r.json()["status_url"], headers=auth("finance")).status_code == 200
    for group in ("x" * 70, "no spaces allowed", "ö"):
        assert upload(client, auth("admin"), "invoice-digital.pdf", group).status_code == 422

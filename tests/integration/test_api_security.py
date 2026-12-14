"""Authentication and authorization at the HTTP boundary."""

import logging
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditEvent
from app.core.logging import JsonFormatter
from app.documents import service as documents
from tests.integration.helpers import upload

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
    unknown = client.post("/api/v1/auth/token", json={"email": "nobody@aurora.example", "password": "wrong-password"})
    assert r.status_code == unknown.status_code == 401
    assert r.json()["message"] == unknown.json()["message"]
    denied = session.scalars(select(AuditEvent).where(AuditEvent.action == "auth.login",
                                                      AuditEvent.outcome == "denied")).all()
    assert len(denied) == 2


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

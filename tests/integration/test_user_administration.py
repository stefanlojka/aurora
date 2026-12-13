"""Administrators create users, change what they may do, and issue API keys (over HTTP).

Unlocking accounts and ending sessions are in test_login_throttle_and_sessions.py.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.audit.models import AuditEvent
from app.identity.models import ApiKey, User
from tests.integration.helpers import upload

pytestmark = pytest.mark.integration

USERS = "/api/v1/admin/users"
NEW_PASSWORD = "A-new-user-2026"
NEW_USER = {"email": "New.Person@aurora.example", "display_name": "New Person", "role": "reviewer",
            "access_groups": ["finance"], "password": NEW_PASSWORD}


def sign_in(client, email: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/token", json={"email": email, "password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def events(session, action: str, resource_id) -> list[AuditEvent]:
    return list(session.scalars(select(AuditEvent).where(
        AuditEvent.action == action, AuditEvent.resource_id == str(resource_id))))


@pytest.fixture
def admin(auth):
    return auth("admin")


def test_a_created_user_can_sign_in_and_work(client, admin, users, session):
    r = client.post(USERS, json=NEW_USER, headers=admin)
    assert r.status_code == 201, r.text
    created = r.json()
    assert (created["email"], created["role"], created["access_groups"], created["is_active"]) == (
        "new.person@aurora.example", "reviewer", ["finance"], True)
    assert not {"password", "password_hash"} & created.keys()

    headers = sign_in(client, NEW_USER["email"])
    assert client.get("/api/v1/auth/me", headers=headers).json()["id"] == created["id"]
    assert upload(client, headers, "invoice-digital.pdf").status_code == 202

    [event] = events(session, "user.created", created["id"])
    assert event.actor_id == users["admin"].id
    assert event.details == {"role": "reviewer", "access_groups": ["finance"]}
    stored = session.get(User, uuid.UUID(created["id"]))
    assert stored.password_hash.startswith("$argon2id$")


@pytest.mark.parametrize(("change", "status"), [
    ({"email": "REVIEWER@aurora.example"}, 409),  # exists already, written differently
    ({"role": "owner"}, 422),
    ({"password": None}, 422),
    ({"password": "too-short"}, 422),
    ({"access_groups": ["no spaces allowed"]}, 422),
])
def test_an_invalid_user_is_not_created(client, admin, session, change, status):
    before = session.scalar(select(func.count()).select_from(User))
    assert client.post(USERS, json=NEW_USER | change, headers=admin).status_code == status
    assert session.scalar(select(func.count()).select_from(User)) == before


def test_a_changed_role_and_group_apply_to_a_signed_in_user_at_once(client, auth, admin, users, session):
    reviewer = auth("finance")
    document = upload(client, reviewer, "invoice-digital.pdf").json()["document"]["id"]
    path = f"{USERS}/{users['finance'].id}"

    r = client.patch(path, json={"access_groups": ["Social-Services"]}, headers=admin)
    assert r.status_code == 200 and r.json()["access_groups"] == ["social-services"]
    assert client.get(f"/api/v1/documents/{document}", headers=reviewer).status_code == 404

    assert upload(client, reviewer, "invoice-digital.pdf", "social-services").status_code == 202
    r = client.patch(path, json={"role": "reader"}, headers=admin)
    assert r.status_code == 200 and r.json()["role"] == "reader"
    r = upload(client, reviewer, "contract-service-agreement.pdf", "social-services")
    assert r.status_code == 403

    groups, role = events(session, "user.updated", users["finance"].id)
    assert groups.details["before"]["access_groups"] == ["finance"]
    assert groups.details["after"]["access_groups"] == ["social-services"]
    assert (role.details["before"]["role"], role.details["after"]["role"]) == ("reviewer", "reader")


def test_administrators_cannot_demote_or_deactivate_themselves(client, admin, users):
    path = f"{USERS}/{users['admin'].id}"
    for change in ({"role": "reader"}, {"is_active": False}):
        assert client.patch(path, json=change, headers=admin).status_code == 422
    assert client.get(USERS, headers=admin).status_code == 200


def test_an_issued_api_key_works_until_its_client_is_deactivated(client, admin, users, session):
    r = client.post(USERS, headers=admin, json={
        "email": "archive@aurora.example", "display_name": "Archive", "role": "integration",
        "access_groups": ["finance"]})
    assert r.status_code == 201, r.text
    user_id = r.json()["id"]
    r = client.post(f"{USERS}/{user_id}/api-keys", json={"name": "archive"}, headers=admin)
    assert r.status_code == 201, r.text
    key = r.json()["api_key"]

    results = "/api/v1/integration/v1/results"
    assert client.get(results, headers={"X-API-Key": key}).status_code == 200
    stored = session.scalar(select(ApiKey).where(ApiKey.user_id == uuid.UUID(user_id)))
    assert stored.last_used_at is not None and key not in (stored.key_hash, stored.prefix)
    [event] = events(session, "api_key.created", user_id)
    assert event.details == {"prefix": stored.prefix, "name": "archive"}  # never the key itself

    assert client.patch(f"{USERS}/{user_id}", json={"is_active": False}, headers=admin).status_code == 200
    assert client.get(results, headers={"X-API-Key": key}).status_code == 401


def test_only_integration_clients_get_api_keys(client, admin, users):
    r = client.post(f"{USERS}/{users['reviewer'].id}/api-keys", json={"name": "x"}, headers=admin)
    assert r.status_code == 422


def test_only_administrators_manage_users(client, auth, users, session):
    target = users["reader"].id
    for who in ("reviewer", "reader", "integration"):
        for method, path, body in (
            ("POST", USERS, NEW_USER),
            ("PATCH", f"{USERS}/{target}", {"role": "admin"}),
            ("POST", f"{USERS}/{users['integration'].id}/api-keys", {"name": "x"}),
        ):
            r = client.request(method, path, json=body, headers=auth(who))
            assert r.status_code == 403, (who, method, path)
    assert session.get(User, target).role == "reader"

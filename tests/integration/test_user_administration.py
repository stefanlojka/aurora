"""Administrators create users, change what they may do, and issue API keys (over HTTP).

Unlocking accounts and ending sessions are in test_login_throttle_and_sessions.py.
"""

from __future__ import annotations

import threading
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


def test_a_person_and_an_integration_client_never_change_into_each_other(client, admin, users, session):
    """An API key would get a person's rights, or a person's sessions an integration client's."""
    for who, role in (("integration", "admin"), ("integration", "reader"), ("reviewer", "integration")):
        r = client.patch(f"{USERS}/{users[who].id}", json={"role": role}, headers=admin)
        assert r.status_code == 422, (who, role)
    session.expire_all()
    assert session.get(User, users["integration"].id).role == "integration"


def test_a_credential_of_the_other_kind_is_refused(client, auth, users, session):
    """Also when the role was changed some other way, for example by an older version."""
    results, key, reviewer = "/api/v1/integration/v1/results", auth("integration"), auth("reviewer")
    session.get(User, users["integration"].id).role = "admin"
    session.get(User, users["reviewer"].id).role = "integration"
    session.commit()
    assert client.get(results, headers=key).status_code == 401
    assert client.get(USERS, headers=key).status_code == 401
    assert client.get(results, headers=reviewer).status_code == 401


def test_one_api_key_is_revoked_and_the_others_go_on(client, admin, users, session):
    """So that a key can be replaced without a gap: make the new one, move the client, revoke the old."""
    keys, results = f"{USERS}/{users['integration'].id}/api-keys", "/api/v1/integration/v1/results"
    new = client.post(keys, json={"name": "new"}, headers=admin).json()["api_key"]
    listed = client.get(keys, headers=admin).json()
    assert [k["name"] for k in listed] == ["new", "test"]
    assert not {"key_hash", "api_key"} & listed[0].keys() and new not in str(listed)
    old = listed[1]

    for _ in range(2):  # the second one changes nothing
        r = client.post(f"/api/v1/admin/api-keys/{old['id']}/revoke", headers=admin)
        assert r.status_code == 200 and r.json()["revoked_at"]
    assert client.get(results, headers={"X-API-Key": users["api_key"]}).status_code == 401
    assert client.get(results, headers={"X-API-Key": new}).status_code == 200
    assert [bool(k["revoked_at"]) for k in client.get(keys, headers=admin).json()] == [False, True]
    [event] = events(session, "api_key.revoked", users["integration"].id)
    assert event.details == {"prefix": old["prefix"], "name": "test"}


def test_only_administrators_see_and_revoke_api_keys(client, auth, users, session):
    key = session.scalar(select(ApiKey))
    for who in ("reviewer", "reader", "integration"):
        assert client.get(f"{USERS}/{key.user_id}/api-keys", headers=auth(who)).status_code == 403
        assert client.post(f"/api/v1/admin/api-keys/{key.id}/revoke", headers=auth(who)).status_code == 403
    unknown = uuid.uuid4()
    assert client.get(f"{USERS}/{unknown}/api-keys", headers=auth("admin")).status_code == 404
    assert client.post(f"/api/v1/admin/api-keys/{unknown}/revoke", headers=auth("admin")).status_code == 404


def test_an_empty_role_is_refused_and_ones_own_role_may_be_repeated(client, admin, users):
    r = client.patch(f"{USERS}/{users['reader'].id}", json={"role": ""}, headers=admin)
    assert r.status_code == 422
    own = {"role": "admin", "access_groups": ["finance"]}
    r = client.patch(f"{USERS}/{users['admin'].id}", json=own, headers=admin)
    assert r.status_code == 200 and r.json()["access_groups"] == ["finance"]


def test_the_same_user_created_twice_at_the_same_moment(client, admin, session):
    start, answers = threading.Barrier(4), []

    def create():
        start.wait()
        answers.append(client.post(USERS, json=NEW_USER, headers=admin).status_code)

    threads = [threading.Thread(target=create) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(answers) == [201, 409, 409, 409]

"""Login throttling and ending sessions (ADR 0008)."""

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.api.deps import settings_dep
from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.db import utcnow
from app.identity import security
from app.identity import service as identity
from app.identity.models import EndedSession, LoginThrottle
from tests.integration.conftest import PASSWORD

pytestmark = pytest.mark.integration

WRONG = "wrong-password"


def login(client, who: str, password: str = PASSWORD):
    return client.post("/api/v1/auth/token", json={"email": f"{who}@aurora.example", "password": password})


def bearer(response) -> dict[str, str]:
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def limits(client, **overrides) -> None:
    s = get_settings().model_copy(update=overrides)
    client.app.dependency_overrides[settings_dep] = lambda: s


def events(session, action: str) -> list[AuditEvent]:
    return list(session.scalars(select(AuditEvent).where(AuditEvent.action == action)))


# --- throttling -----------------------------------------------------------------------


def test_five_failures_lock_the_account_even_for_the_right_password(client, users, session):
    assert [login(client, "reviewer", WRONG).status_code for _ in range(5)] == [401] * 5
    r = login(client, "reviewer")
    assert r.status_code == 429
    assert 0 < int(r.headers["Retry-After"]) <= 15 * 60
    assert r.json()["message"] == "Too many failed sign-ins. Try again later."
    assert [e.details["scope"] for e in events(session, "auth.locked")] == ["account"]
    refused = [e for e in events(session, "auth.login") if e.details.get("reason") == "locked"]
    assert len(refused) == 1 and refused[0].outcome == "denied"
    assert login(client, "finance").status_code == 200  # other accounts are unaffected


def test_an_unknown_email_locks_like_a_real_one(client, users):
    """Otherwise the lock would tell which accounts exist."""
    for who in ("reviewer", "nobody"):
        assert [login(client, who, WRONG).status_code for _ in range(6)] == [401] * 5 + [429]


def test_a_successful_sign_in_resets_the_account_count(client, users):
    for _ in range(4):
        login(client, "reviewer", WRONG)
    assert login(client, "reviewer").status_code == 200
    assert [login(client, "reviewer", WRONG).status_code for _ in range(4)] == [401] * 4
    assert login(client, "reviewer").status_code == 200


def test_an_address_locks_across_accounts(client, users, session):
    limits(client, login_max_failures_per_address=3)
    assert [login(client, who, WRONG).status_code for who in ("reviewer", "finance", "social")] == [401] * 3
    assert login(client, "admin").status_code == 429
    assert [e.details["scope"] for e in events(session, "auth.locked")] == ["address"]


def test_a_lock_expires(client, users, session):
    for _ in range(5):
        login(client, "reviewer", WRONG)
    session.execute(update(LoginThrottle).values(locked_until=utcnow() - timedelta(seconds=1)))
    session.commit()
    assert login(client, "reviewer").status_code == 200


def test_the_throttle_stores_neither_email_nor_address(client, users, session):
    login(client, "reviewer", WRONG)
    rows = session.scalars(select(LoginThrottle)).all()
    assert sorted(r.scope for r in rows) == ["account", "address"]
    assert all(len(r.key) == 64 and "reviewer" not in r.key and "testclient" not in r.key for r in rows)


def test_a_limit_of_zero_turns_throttling_off(client, users, session):
    limits(client, login_max_failures_per_account=0, login_max_failures_per_address=0)
    assert {login(client, "reviewer", WRONG).status_code for _ in range(8)} == {401}
    assert login(client, "reviewer").status_code == 200
    assert session.scalars(select(LoginThrottle)).all() == []


def test_an_admin_can_unlock_an_account(client, users, auth, session):
    admin = auth("admin")  # signed in before the address sees any failure
    for _ in range(5):
        login(client, "reviewer", WRONG)
    listed = {u["email"]: u for u in client.get("/api/v1/admin/users", headers=admin).json()}
    assert listed["reviewer@aurora.example"]["locked_until"] is not None
    assert listed["finance@aurora.example"]["locked_until"] is None
    path = f"/api/v1/admin/users/{users['reviewer'].id}/unlock"
    assert client.post(path, headers=auth("finance")).status_code == 403
    r = client.post(path, headers=admin)
    assert r.status_code == 200 and r.json()["locked_until"] is None
    assert login(client, "reviewer").status_code == 200
    assert [e.details for e in events(session, "user.unlocked")] == [{"was_locked": True}]


# --- ending sessions --------------------------------------------------------------------


def me(client, headers) -> int:
    return client.get("/api/v1/auth/me", headers=headers).status_code


def test_sign_out_ends_only_the_session_it_came_from(client, users, session):
    phone, computer = bearer(login(client, "reviewer")), bearer(login(client, "reviewer"))
    assert client.post("/api/v1/auth/logout", headers=phone).status_code == 204
    assert me(client, phone) == 401
    assert client.post("/api/v1/auth/logout", headers=phone).status_code == 401
    assert me(client, computer) == 200
    assert me(client, bearer(login(client, "reviewer"))) == 200
    assert [e.actor_id for e in events(session, "auth.logout")] == [users["reviewer"].id]
    assert events(session, "auth.logout_everywhere") == []


def test_an_ended_session_is_remembered_until_its_token_would_be_refused_anyway(client, users, session):
    headers = bearer(login(client, "reviewer"))
    token = security.decode_access_token(get_settings(), headers["Authorization"].removeprefix("Bearer "))
    client.post("/api/v1/auth/logout", headers=headers)
    row = session.scalars(select(EndedSession)).one()
    assert row.token_id == token.id
    ttl = timedelta(minutes=get_settings().access_token_ttl_minutes)
    left = row.expires_at - utcnow()
    assert ttl < left <= ttl + security.CLOCK_TOLERANCE  # a token works that much longer


def test_signing_out_forgets_sessions_that_expired(client, users, session):
    now = utcnow()
    session.add_all([EndedSession(token_id="expired", expires_at=now - timedelta(seconds=1)),
                     EndedSession(token_id="still-valid", expires_at=now + timedelta(minutes=5))])
    session.commit()
    client.post("/api/v1/auth/logout", headers=bearer(login(client, "reviewer")))
    left = set(session.scalars(select(EndedSession.token_id)))
    assert len(left) == 2 and "still-valid" in left and "expired" not in left


def test_signing_out_twice_at_the_same_time_is_one_sign_out(client, users, session):
    headers = bearer(login(client, "reviewer"))
    token = security.decode_access_token(get_settings(), headers["Authorization"].removeprefix("Bearer "))
    principal = identity.to_principal(users["reviewer"], token=token)
    identity.sign_out(session, principal)
    identity.sign_out(session, principal)  # checked before the first one was saved
    session.commit()
    assert me(client, headers) == 401


def test_sign_out_everywhere_ends_every_session_of_that_user_only(client, users, session):
    first, second = bearer(login(client, "reviewer")), bearer(login(client, "reviewer"))
    other = bearer(login(client, "finance"))
    assert client.post("/api/v1/auth/logout-everywhere", headers=first).status_code == 204
    assert client.get("/api/v1/auth/me", headers=first).status_code == 401
    assert client.get("/api/v1/auth/me", headers=second).status_code == 401
    assert client.get("/api/v1/auth/me", headers=other).status_code == 200
    assert client.get("/api/v1/auth/me", headers=bearer(login(client, "reviewer"))).status_code == 200
    assert [e.actor_id for e in events(session, "auth.logout_everywhere")] == [users["reviewer"].id]
    assert events(session, "auth.logout") == []


def test_an_admin_can_end_a_users_sessions(client, users, auth, session):
    token = bearer(login(client, "reviewer"))
    path = f"/api/v1/admin/users/{users['reviewer'].id}/revoke-sessions"
    assert client.post(path, headers=auth("finance")).status_code == 403
    assert client.post(path, headers=auth("admin")).status_code == 200
    assert client.get("/api/v1/auth/me", headers=token).status_code == 401
    assert len(events(session, "user.sessions_revoked")) == 1


def test_reactivating_an_account_does_not_revive_its_old_tokens(client, users, auth):
    token = bearer(login(client, "reviewer"))
    path = f"/api/v1/admin/users/{users['reviewer'].id}"
    assert client.patch(path, json={"is_active": False}, headers=auth("admin")).status_code == 200
    assert client.patch(path, json={"is_active": True}, headers=auth("admin")).status_code == 200
    assert client.get("/api/v1/auth/me", headers=token).status_code == 401
    assert login(client, "reviewer").status_code == 200


@pytest.mark.parametrize("path", ["logout", "logout-everywhere"])
def test_an_api_key_cannot_sign_out(client, auth, path):
    assert client.post(f"/api/v1/auth/{path}", headers=auth("integration")).status_code == 422


@pytest.mark.parametrize("body", [
    {"email": "a" * 255, "password": "x"}, {"email": "a@aurora.example", "password": "x" * 201}])
def test_an_oversized_sign_in_is_refused_before_any_check(client, body, monkeypatch):
    monkeypatch.setattr("app.identity.security.verify_password", lambda *_: pytest.fail("checked"))
    assert client.post("/api/v1/auth/token", json=body).status_code == 422

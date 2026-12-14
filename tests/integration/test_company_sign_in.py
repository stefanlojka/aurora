"""Signing in with a company account (docs/security/company-sign-in.md), against a small provider
in this process."""

from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from app.api.deps import settings_dep
from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.identity import oidc
from app.identity.models import User
from tests.integration.company_provider import CLIENT, SECRET, CompanyProvider
from tests.integration.conftest import PASSWORD

pytestmark = pytest.mark.integration

RETURN = "http://localhost:8080/signed-in"
AUTH = "/api/v1/auth"


@pytest.fixture
def provider():
    p = CompanyProvider()
    yield p
    p.close()


@pytest.fixture
def configure(client, provider):
    """Turns company sign-in on, with changes."""
    def go(**changes) -> None:
        s = get_settings().model_copy(update={
            "oidc_issuer": provider.issuer, "oidc_client_id": CLIENT, "oidc_client_secret": SECRET,
            "oidc_redirect_url": RETURN} | changes)
        client.app.dependency_overrides[settings_dep] = lambda: s

    # The test client talks HTTP to "testserver", so it keeps the cookie like a browser.
    go()
    return go


def start(client) -> str:
    r = client.post(f"{AUTH}/oidc/start")
    assert r.status_code == 200, r.text
    return r.json()["url"]


def finish(client, code: str, state: str):
    return client.post(f"{AUTH}/oidc/finish", json={"code": code, "state": state})


def sign_in(client, provider, **claims):
    return finish(client, *provider.sign_in(start(client), **claims))


def me(client, response) -> dict:
    assert response.status_code == 200, response.text
    return client.get(f"{AUTH}/me", headers=bearer(response)).json()


def bearer(response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def password(client, who: str):
    return client.post(f"{AUTH}/token", json={"email": f"{who}@aurora.example", "password": PASSWORD})


def events(session, action: str) -> list[AuditEvent]:
    return list(session.scalars(
        select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)))


def user(session, who: str) -> User:
    session.expire_all()
    return session.scalar(select(User).where(User.email == f"{who}@aurora.example"))


# --- who it is ------------------------------------------------------------------------


def test_the_first_sign_in_connects_the_account_and_later_only_the_id_counts(
        client, configure, provider, users, session):
    first = me(client, sign_in(client, provider, email="Finance@Aurora.example"))
    assert (first["email"], first["role"], first["company_account"]) == ("finance@aurora.example", "reviewer", True)
    # Their address changed, and "reviewer" is now somebody else's.
    later = me(client, sign_in(client, provider, email="reviewer@aurora.example"))
    assert later["id"] == first["id"]
    assert user(session, "reviewer").oidc_subject is None
    [connected] = events(session, "user.company_account_connected")
    assert connected.resource_id == first["id"]
    assert [e.details for e in events(session, "auth.login")] == [{"method": "company"}] * 2


def test_an_address_given_to_somebody_else_doesnt_open_the_account(client, configure, provider, users, session):
    me(client, sign_in(client, provider))
    r = sign_in(client, provider, sub="person-2")  # same email, another person
    assert (r.status_code, r.json()["error"]) == (403, "no_account")
    assert user(session, "finance").oidc_subject == "person-1"


@pytest.mark.parametrize("claims", [
    {"email": "nobody@aurora.example"},
    {"email_verified": False},
    {"email_verified": "true"},  # must be true, not a text
    {"email_verified": None},
    {"email": None},
    {"email": "integration@aurora.example"},
])
def test_without_an_account_or_a_verified_address_nobody_gets_in(client, configure, provider, users, session, claims):
    r = sign_in(client, provider, **claims)
    assert (r.status_code, r.json()["error"]) == (403, "no_account")
    assert session.scalars(select(User).where(User.oidc_subject.is_not(None))).all() == []
    [denied] = events(session, "auth.login")
    assert (denied.outcome, denied.details) == ("denied", {"method": "company", "reason": "no account"})


def test_a_deactivated_user_is_refused_with_the_same_answer(client, configure, provider, users, session):
    unknown = sign_in(client, provider, email="nobody@aurora.example").json()
    me(client, sign_in(client, provider))
    user(session, "finance").is_active = False
    session.commit()
    r = sign_in(client, provider)
    assert (r.status_code, r.json()["message"]) == (403, unknown["message"])
    assert events(session, "auth.login")[-1].details["reason"] == "disabled"


def test_connecting_ends_sessions_begun_with_the_password(client, configure, provider, users):
    old = bearer(password(client, "finance"))
    new = bearer(sign_in(client, provider))
    assert client.get(f"{AUTH}/me", headers=old).status_code == 401
    assert client.get(f"{AUTH}/me", headers=new).status_code == 200
    again = bearer(sign_in(client, provider))  # an ordinary sign-in ends nothing
    assert [client.get(f"{AUTH}/me", headers=h).status_code for h in (new, again)] == [200, 200]


def test_a_new_provider_takes_over_the_accounts_of_the_old_one(client, configure, provider, users, session):
    me(client, sign_in(client, provider))
    with_old = user(session, "finance").oidc_issuer
    second = CompanyProvider()
    try:
        configure(oidc_issuer=second.issuer)
        me(client, sign_in(client, second, sub="other-id"))
        assert (user(session, "finance").oidc_issuer, user(session, "finance").oidc_subject) == (
            second.issuer, "other-id") != (with_old, "person-1")
    finally:
        second.close()


# --- the round trip -------------------------------------------------------------------


def test_the_cookie_is_kept_from_scripts_and_other_addresses(client, configure):
    cookie = client.post(f"{AUTH}/oidc/start").headers["set-cookie"]
    assert {"HttpOnly", "SameSite=strict", f"Path={AUTH}/oidc", "Max-Age=600"} <= set(cookie.split("; "))
    assert "Secure" not in cookie
    configure(oidc_redirect_url="https://aurora.example/signed-in")
    assert "Secure" in client.post(f"{AUTH}/oidc/start").headers["set-cookie"].split("; ")


def test_a_code_from_another_browser_or_sign_in_is_refused(client, configure, provider, users, monkeypatch):
    code, state = provider.sign_in(start(client))
    client.cookies.clear()
    assert finish(client, code, state).status_code == 401  # pushed onto another browser
    start(client)
    assert finish(client, code, state).status_code == 401  # an older sign-in of this browser
    own = provider.sign_in(start(client))
    assert finish(client, code, own[1]).status_code == 401  # somebody else's code: the verifier differs
    code, state = provider.sign_in(start(client))
    monkeypatch.setattr(oidc, "COOKIE_SECONDS", -1)
    assert finish(client, code, state).status_code == 401  # took too long


def test_the_state_must_match_even_when_everything_else_does(client, configure, provider, users):
    code, state = provider.sign_in(start(client))
    for wrong in (state[:-1], "another", "\u00e5"):
        assert finish(client, code, wrong).status_code == 401
    assert provider.codes  # the code wasn't even sent to the provider
    assert finish(client, code, state).status_code == 200


def test_a_code_works_once_and_the_cookie_is_removed(client, configure, provider, users):
    code, state = provider.sign_in(start(client))
    kept = client.cookies.get(oidc.COOKIE)
    assert finish(client, code, state).status_code == 200
    assert client.cookies.get(oidc.COOKIE) is None
    client.cookies.set(oidc.COOKIE, kept)
    assert finish(client, code, state).status_code == 401


NOW = int(time.time())


@pytest.mark.parametrize("claims", [
    {"iss": "http://127.0.0.1/other"},
    {"aud": "another-client"},
    {"aud": [CLIENT, "another-client"]},  # without saying who asked
    {"azp": "another-client"},
    {"nonce": "another"},
    {"nonce": None},
    {"exp": NOW - 3600},
    {"iat": NOW + 3600},
    {"exp": None},
    {"sub": None},
    {"sub": "x" * 256},
    {"sub": "person\x00"},
])
def test_a_wrong_id_token_is_refused(client, configure, provider, users, session, claims):
    r = sign_in(client, provider, **claims)
    assert (r.status_code, r.json()["error"]) == (401, "unauthenticated")
    assert user(session, "finance").oidc_subject is None


@pytest.mark.parametrize("algorithm", ["none", "HS256", "another key"])
def test_a_forged_signature_is_refused(client, configure, provider, users, algorithm):
    if algorithm == "another key":
        provider.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    else:
        provider.algorithm = algorithm
    assert sign_in(client, provider).status_code == 401


def test_a_required_level_is_asked_for_and_insisted_on(client, configure, provider, users):
    configure(oidc_required_acr="two-factors")
    assert "acr_values=two-factors" in start(client)
    assert sign_in(client, provider, acr="password").status_code == 401
    assert sign_in(client, provider).status_code == 401
    assert sign_in(client, provider, acr="two-factors").status_code == 200


def test_another_claim_can_hold_the_permanent_id(client, configure, provider, users, session):
    configure(oidc_subject_claim="oid")
    assert sign_in(client, provider).status_code == 401  # it isn't there
    me(client, sign_in(client, provider, oid="object-1"))
    assert user(session, "finance").oidc_subject == "object-1"


# --- the provider has a problem -------------------------------------------------------


def test_an_unreachable_or_wrong_provider_is_a_503(client, configure, provider, users):
    description = "/.well-known/openid-configuration"
    for path, status in ((description, 500), (description, 302)):
        provider.status = {path: status}
        r = client.post(f"{AUTH}/oidc/start")
        assert (r.status_code, r.json()["error"]) == (503, "provider_unavailable")
    provider.status = {}
    for change in ({"issuer": "http://127.0.0.1/other"}, {"token_endpoint": "http://plain.example/token"},
                   {"jwks_uri": None}):
        provider.description = change
        assert client.post(f"{AUTH}/oidc/start").status_code == 503
    provider.description = {}
    start(client)  # the failures weren't remembered
    for path in ("/token", "/keys"):
        code, state = provider.sign_in(start(client))
        provider.status = {path: 500}
        assert finish(client, code, state).status_code == 503
        provider.status = {}
    for path in ("/token", "/keys"):
        oidc._provider.cache_clear()  # it keeps the keys it has read
        code, state = provider.sign_in(start(client))
        provider.raw = {path: b"<html>"}
        assert finish(client, code, state).status_code == 503
        provider.raw = {}
    configure(oidc_issuer="http://127.0.0.1:9/nobody")
    assert client.post(f"{AUTH}/oidc/start").status_code == 503


def test_a_hanging_provider_leaves_threads_for_everybody_else(client, configure):
    for _ in range(oidc.MAX_AT_ONCE):
        assert oidc._places.acquire(blocking=False)
    try:
        r = client.post(f"{AUTH}/oidc/start")
        assert (r.status_code, r.json()["error"]) == (503, "provider_unavailable")
    finally:
        for _ in range(oidc.MAX_AT_ONCE):
            oidc._places.release()
    start(client)


def test_the_client_secret_isnt_sent_after_a_redirect_or_shown(client, configure, provider, users, caplog):
    code, state = provider.sign_in(start(client))
    provider.status = {"/token": 302}
    r = finish(client, code, state)
    assert r.status_code == 401
    assert "/elsewhere" not in provider.requests
    configure(oidc_client_secret="a-wrong-secret")
    provider.status = {}
    r = sign_in(client, provider)
    assert r.status_code == 401
    assert "a-wrong-secret" not in r.text + caplog.text and code not in caplog.text


def test_a_provider_that_wants_the_secret_in_the_body(client, configure, provider, users):
    provider.description = {"token_endpoint_auth_methods_supported": ["client_secret_post"]}
    assert sign_in(client, provider).status_code == 200


def test_waiting_for_the_provider_takes_no_database_turn(client, configure, provider, users, monkeypatch):
    """A slow provider would otherwise stop the whole API."""
    from app.api import deps

    order = []
    monkeypatch.setattr(oidc, "finish", lambda *a: order.append("provider") or oidc.CompanyIdentity("i", "s", None))
    original = client.app.dependency_overrides[deps.get_db]

    def noted():
        order.append("database")
        yield from original()

    client.app.dependency_overrides[deps.get_db] = noted
    assert finish(client, "code", "state").status_code == 403
    assert order == ["provider", "database"]


# --- passwords ------------------------------------------------------------------------


def test_a_connected_user_cant_go_around_the_company(client, configure, provider, users, session):
    me(client, sign_in(client, provider))
    r = password(client, "finance")
    assert (r.status_code, r.json()["message"]) == (401, "Invalid credentials")
    assert events(session, "auth.login")[-1].details == {"reason": "company account required"}
    assert password(client, "reviewer").status_code == 200  # not connected
    configure(oidc_issuer="")  # the company sign-in was turned off again
    assert password(client, "finance").status_code == 200


def test_passwords_can_be_limited_to_administrators_or_turned_off(client, configure, users, session):
    configure(password_sign_in="admins")
    assert [password(client, w).status_code for w in ("admin", "reviewer")] == [200, 401]
    configure(password_sign_in="none")
    r = password(client, "admin")
    assert (r.status_code, r.json()["message"]) == (
        403, "Sign in with your company account. Passwords are turned off.")


def test_the_sign_in_page_learns_what_is_possible(client, configure):
    assert client.get(f"{AUTH}/options").json() == {"password": True, "company": True}
    configure(password_sign_in="none")
    assert client.get(f"{AUTH}/options").json() == {"password": False, "company": True}
    configure(oidc_issuer="")
    assert client.get(f"{AUTH}/options").json() == {"password": True, "company": False}
    assert client.post(f"{AUTH}/oidc/start").status_code == 404
    assert finish(client, "a", "b").status_code == 404


# --- administration -------------------------------------------------------------------


def connect(client, admin, who, subject):
    return client.post(f"/api/v1/admin/users/{who.id}/company-account", json={"subject": subject}, headers=admin)


def test_an_administrator_connects_and_disconnects_by_id(client, configure, provider, users, auth, session):
    admin = auth("admin")
    old = auth("finance")
    assert connect(client, admin, users["finance"], "object-7").json()["company_account"] is True
    assert client.get(f"{AUTH}/me", headers=old).status_code == 401
    assert me(client, sign_in(client, provider, sub="object-7", email=None))["id"] == str(users["finance"].id)
    assert connect(client, admin, users["reviewer"], "object-7").status_code == 409
    assert connect(client, admin, users["integration"], "object-8").status_code == 422
    assert connect(client, admin, users["reviewer"], "with\x00nul").status_code == 422
    assert connect(client, admin, users["finance"], None).json()["company_account"] is False
    assert sign_in(client, provider, sub="object-7", email=None).status_code == 403
    assert password(client, "finance").status_code == 200
    for action in ("user.company_account_connected", "user.company_account_disconnected"):
        assert [e.actor_id for e in events(session, action)] == [users["admin"].id]
    assert connect(client, auth("reviewer"), users["finance"], "x").status_code == 403


def test_a_new_user_needs_no_password_once_there_is_a_company_sign_in(client, configure, provider, auth):
    new = {"email": "new.person@aurora.example", "display_name": "New Person", "role": "reader",
           "access_groups": ["finance"]}
    assert client.post("/api/v1/admin/users", json=new, headers=auth("admin")).status_code == 201
    assert me(client, sign_in(client, provider, email=new["email"]))["role"] == "reader"
    r = client.post(f"{AUTH}/token", json={"email": new["email"], "password": ""})
    assert r.status_code == 401


def test_the_stand_in_signs_like_a_real_provider(provider):
    """Otherwise the refusals above could have another reason."""
    with pytest.raises(jwt.InvalidAlgorithmError):
        jwt.decode(jwt.encode({"a": 1}, SECRET, "HS256"), SECRET, algorithms=oidc.ALGORITHMS)

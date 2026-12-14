"""The API refuses to start with a company sign-in that can't work (Settings.check_sign_in)."""

from __future__ import annotations

import pytest

from app.core.config import Settings, is_safe_url

COMPLETE = {
    "jwt_secret": "x" * 40,
    "oidc_issuer": "https://login.example/realms/company",
    "oidc_client_id": "aurora",
    "oidc_client_secret": "a-secret",
    "oidc_redirect_url": "https://aurora.example/signed-in",
}


def check(**changes) -> None:
    Settings(_env_file=None, **(COMPLETE | changes)).check_sign_in()


def test_complete_settings_and_none_at_all_are_fine():
    check()
    check(password_sign_in="none")
    check(oidc_issuer="", oidc_client_id="", oidc_client_secret="", oidc_redirect_url="")


@pytest.mark.parametrize(("changes", "named"), [
    ({"oidc_client_id": ""}, "AURORA_OIDC_CLIENT_ID"),
    ({"oidc_client_secret": ""}, "AURORA_OIDC_CLIENT_SECRET"),
    ({"oidc_client_secret": "CHANGE-ME-secret"}, "AURORA_OIDC_CLIENT_SECRET"),
    ({"oidc_redirect_url": ""}, "AURORA_OIDC_REDIRECT_URL"),
    ({"oidc_redirect_url": "http://aurora.example/signed-in"}, "AURORA_OIDC_REDIRECT_URL"),
    ({"oidc_issuer": "http://login.example"}, "AURORA_OIDC_ISSUER"),
    # Nobody could sign in any more.
    ({"oidc_issuer": "", "password_sign_in": "none"}, "AURORA_PASSWORD_SIGN_IN"),
    ({"oidc_issuer": "", "password_sign_in": "admins"}, "AURORA_PASSWORD_SIGN_IN"),
])
def test_what_cant_work_is_refused_by_name(changes, named):
    with pytest.raises(RuntimeError, match=named) as error:
        check(**changes)
    assert "a-secret" not in str(error.value)


def test_only_https_or_this_machine_is_safe():
    assert all(map(is_safe_url, ("https://a.example/x", "http://localhost:8080", "http://127.0.0.1:1", "http://[::1]/")))
    assert not any(map(is_safe_url, (
        "http://a.example", "http://localhost.a.example", "https://", "ftp://localhost", "", "//a.example")))

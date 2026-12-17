import json
import logging
import uuid
from datetime import timedelta

import pytest

from app.core.config import Settings
from app.core.db import utcnow
from app.core.errors import Unauthenticated
from app.core.logging import JsonFormatter, mask
from app.identity import security


def settings(**kw) -> Settings:
    return Settings(_env_file=None, profile="test", **kw)


def test_password_hash_roundtrip():
    h = security.hash_password("correct horse battery")
    assert h != "correct horse battery"
    assert security.verify_password("correct horse battery", h)
    assert not security.verify_password("wrong", h)


def test_token_roundtrip_and_tamper_detection():
    s = settings()
    uid = uuid.uuid4()
    token, _ = security.create_access_token(s, uid, "reviewer", 3)
    decoded = security.decode_access_token(s, token)
    assert (decoded.user_id, decoded.version) == (uid, 3)
    again, _ = security.create_access_token(s, uid, "reviewer", 3)
    assert security.decode_access_token(s, again).id != decoded.id  # each sign-in is its own session
    with pytest.raises(Unauthenticated):
        # Change a signature character that carries all 6 bits (the last one carries 4).
        security.decode_access_token(s, token[:-2] + ("A" if token[-2] != "A" else "B") + token[-1])
    other = settings(jwt_secret="another-secret-of-sufficient-length-0123456789")
    with pytest.raises(Unauthenticated):
        security.decode_access_token(other, token)


@pytest.mark.parametrize(("issued", "accepted"), [
    (timedelta(seconds=5), True),  # the clock was set back since, or another server issued it
    (timedelta(seconds=60), False),
    (-timedelta(minutes=60, seconds=5), True),  # just expired
    (-timedelta(minutes=60, seconds=60), False),
])
def test_a_small_clock_difference_doesnt_refuse_a_token(monkeypatch, issued, accepted):
    s = settings(access_token_ttl_minutes=60)
    now = utcnow()
    monkeypatch.setattr(security, "utcnow", lambda: now + issued)
    uid = uuid.uuid4()
    token, _ = security.create_access_token(s, uid, "reviewer", 0)
    if accepted:
        assert security.decode_access_token(s, token).user_id == uid
    else:
        with pytest.raises(Unauthenticated):
            security.decode_access_token(s, token)


def test_a_token_that_signing_out_cannot_end_is_refused():
    """Ending one session needs the token's id; ending all of a user's needs the version."""
    import jwt

    s = settings()
    token, _ = security.create_access_token(s, uuid.uuid4(), "reviewer", 0)
    claims = jwt.decode(token, s.jwt_secret, algorithms=["HS256"], audience=s.jwt_audience)
    for bad in ({k: v for k, v in claims.items() if k != "ver"}, {**claims, "ver": "0"},
                {k: v for k, v in claims.items() if k != "jti"}, {**claims, "jti": 7}):
        with pytest.raises(Unauthenticated):
            security.decode_access_token(s, jwt.encode(bad, s.jwt_secret, algorithm="HS256"))


def test_api_keys_are_stored_hashed():
    full, prefix, digest = security.generate_api_key()
    assert full.startswith(f"ak_{prefix}.")
    assert digest != full and security.api_key_matches(full, digest)
    assert security.parse_api_key_prefix(full) == prefix
    assert not security.api_key_matches(full + "x", digest)


def test_strict_profiles_reject_insecure_secrets(monkeypatch):
    monkeypatch.delenv("AURORA_S3_SECRET_KEY", raising=False)  # CI sets one
    with pytest.raises(ValueError, match="AURORA_S3_SECRET_KEY"):
        Settings(_env_file=None, profile="production")  # the development storage key
    with pytest.raises(ValueError, match="AURORA_S3_SECRET_KEY"):
        Settings(_env_file=None, profile="production", s3_secret_key="minioadmin")
    Settings(_env_file=None, profile="production", s3_secret_key="s3-" + "y" * 30)


def test_strict_profiles_send_no_documents_unencrypted():
    ok = {"jwt_secret": "x" * 40, "s3_secret_key": "s3-" + "y" * 30}
    with pytest.raises(ValueError, match="AURORA_S3_ENDPOINT_URL must start with https"):
        Settings(_env_file=None, profile="production", s3_endpoint_url="http://minio:9000", **ok)
    for url in ("https://minio:9000", "http://localhost:9000", None):  # None: Amazon's own address
        Settings(_env_file=None, profile="production", s3_endpoint_url=url, **ok)


def test_strict_profiles_reject_unreplaced_example_placeholders():
    ok = {"jwt_secret": "x" * 40, "s3_secret_key": "s3-" + "y" * 30, "seed_demo_users": True,
          "demo_password": "Demo-password-1"}
    Settings(_env_file=None, profile="demo", **ok)  # valid configuration is accepted
    for key in ("jwt_secret", "s3_secret_key", "demo_password"):
        values = {**ok, key: "CHANGE-ME-generate-a-long-random-value-here"}
        with pytest.raises(ValueError, match="CHANGE-ME"):
            Settings(_env_file=None, profile="demo", **values)


def test_masking_of_personal_data():
    text = (
        "mail nora@example.org iban SE45 5000 0000 0583 9825 7466 id 19800101-1234 "
        "Bearer abc+def/123= Basic dXNlcjpwYXNz key ak_deadbeef.secret_token_99"
    )
    masked = mask(text)
    for secret in (
        "nora@example.org", "5000 0000", "19800101-1234",
        "abc+def/123=", "dXNlcjpwYXNz", "ak_deadbeef.secret_token_99",
    ):
        assert secret not in masked



@pytest.mark.parametrize("own_id", [
    "12345678-1234-4302-adf7-bcce888726e4",  # starts like a personal number
    "abcdef12-ab34-4302-adf7-123456789012",  # ends like one
])
def test_masking_keeps_our_own_ids(own_id):
    """A failure test once looked for a run in the logs, and its id had been masked."""
    assert mask(f"run {own_id} of documents/{own_id}/original") == f"run {own_id} of documents/{own_id}/original"
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "processed", None, None)
    record.run_id = own_id
    assert json.loads(JsonFormatter("test").format(record))["run_id"] == own_id


@pytest.mark.parametrize("number", ["19800101-1234", "800101-1234", "800101+1234", "198001011234", "8001011234"])
def test_masking_of_personal_numbers_in_every_form(number):
    own_id = "12345678-1234-4302-adf7-bcce888726e4"
    assert mask(f"{number}, run {own_id}: {number}") == f"[personal-id], run {own_id}: [personal-id]"


def test_json_logs_redact_sensitive_keys():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "processed", None, None)
    record.text = "Patient: Nora Karlsson"
    record.run_id = "r1"
    out = json.loads(JsonFormatter("test").format(record))
    assert out["text"] == "[redacted]"
    assert out["run_id"] == "r1"
    assert out["service"] == "test"


def test_nginx_overwrites_the_forwarded_client_address():
    """The API takes the first X-Forwarded-For entry as the client (login throttling, logs).

    Appending ($proxy_add_x_forwarded_for) would let a client pick that entry itself.
    """
    from pathlib import Path

    conf = (Path(__file__).resolve().parents[2] / "infrastructure/docker/nginx/app.conf").read_text()
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in conf
    assert "$proxy_add_x_forwarded_for" not in conf


def test_a_process_without_a_jwt_secret_fails_closed(monkeypatch):
    """The OCR worker gets no AURORA_JWT_SECRET: accepted, but nothing can sign or check tokens."""
    ok = {"s3_secret_key": "s3-" + "y" * 30}
    s = Settings(_env_file=None, profile="production", **ok)
    assert s.jwt_secret == ""
    with pytest.raises(RuntimeError, match="AURORA_JWT_SECRET is not set"):
        security.create_access_token(s, uuid.uuid4(), "admin", 0)
    with pytest.raises(RuntimeError, match="AURORA_JWT_SECRET is not set"):
        security.decode_access_token(s, "a.b.c")
    from app import main
    monkeypatch.setattr(main, "get_settings", lambda: s)
    with pytest.raises(RuntimeError, match="AURORA_JWT_SECRET is not set"):
        main.create_app()


def test_development_and_test_profiles_fall_back_to_the_dev_secret():
    from app.core.config import DEV_JWT_SECRET
    for profile in ("development", "test"):
        assert Settings(_env_file=None, profile=profile).signing_secret() == DEV_JWT_SECRET

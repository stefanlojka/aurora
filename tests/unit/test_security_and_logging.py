import json
import logging
import uuid

import pytest

from app.core.config import Settings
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
    token, _ = security.create_access_token(s, uid, "reviewer")
    assert security.decode_access_token(s, token) == uid
    with pytest.raises(Unauthenticated):
        security.decode_access_token(s, token[:-2] + ("A" if token[-1] != "A" else "B") + token[-1])
    other = settings(jwt_secret="another-secret-of-sufficient-length-0123456789")
    with pytest.raises(Unauthenticated):
        security.decode_access_token(other, token)


def test_api_keys_are_stored_hashed():
    full, prefix, digest = security.generate_api_key()
    assert full.startswith(f"ak_{prefix}.")
    assert digest != full and security.api_key_matches(full, digest)
    assert security.parse_api_key_prefix(full) == prefix
    assert not security.api_key_matches(full + "x", digest)


def test_strict_profiles_reject_insecure_secrets():
    with pytest.raises(ValueError):
        Settings(_env_file=None, profile="production")
    with pytest.raises(ValueError):
        Settings(_env_file=None, profile="production", jwt_secret="x" * 40, s3_secret_key="s3-" + "y" * 30,
                 seed_demo_users=True, demo_password="Demo-password-1")


def test_strict_profiles_reject_unreplaced_example_placeholders():
    ok = {"jwt_secret": "x" * 40, "s3_secret_key": "s3-" + "y" * 30, "seed_demo_users": True,
          "demo_password": "Demo-password-1"}
    Settings(_env_file=None, profile="demo", **ok)  # valid configuration is accepted
    for key in ("jwt_secret", "s3_secret_key", "demo_password"):
        values = {**ok, key: "CHANGE-ME-generate-a-long-random-value-here"}
        with pytest.raises(ValueError, match="CHANGE-ME"):
            Settings(_env_file=None, profile="demo", **values)


def test_masking_of_personal_data():
    text = "mail nora@example.org iban SE45 5000 0000 0583 9825 7466 id 19800101-1234 Bearer abc.def"
    masked = mask(text)
    for secret in ("nora@example.org", "5000 0000", "19800101-1234", "abc.def"):
        assert secret not in masked


def test_json_logs_redact_sensitive_keys():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "processed", None, None)
    record.text = "Patient: Nora Karlsson"
    record.run_id = "r1"
    out = json.loads(JsonFormatter("test").format(record))
    assert out["text"] == "[redacted]"
    assert out["run_id"] == "r1"
    assert out["service"] == "test"

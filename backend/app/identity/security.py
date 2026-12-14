"""Credential handling: password hashing, access tokens and API keys."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import Settings
from app.core.db import utcnow
from app.core.errors import Unauthenticated
from app.identity.policy import AccessToken

_hasher = PasswordHasher()
# Used to equalise timing when the user does not exist.
_DUMMY_HASH = _hasher.hash("timing-equaliser")

API_KEY_PREFIX = "ak_"

# A clock that is corrected by a fraction of a second, or two servers whose clocks differ
# slightly, make a token that was just issued look as if it came from the future.
CLOCK_TOLERANCE = timedelta(seconds=10)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def create_access_token(
    settings: Settings, user_id: uuid.UUID, role: str, version: int
) -> tuple[str, int]:
    ttl = settings.access_token_ttl_minutes * 60
    now = utcnow()
    claims = {
        "sub": str(user_id),
        "role": role,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        # Names this session, so that it can be ended alone.
        "jti": secrets.token_hex(8),
        # The user's token_version when issued: raising it ends all sessions of the user.
        "ver": version,
    }
    return jwt.encode(claims, settings.signing_secret(), algorithm="HS256"), ttl


def decode_access_token(settings: Settings, token: str) -> AccessToken:
    try:
        claims = jwt.decode(
            token,
            settings.signing_secret(),
            algorithms=["HS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            leeway=CLOCK_TOLERANCE,
            options={"require": ["exp", "iat", "sub", "iss", "aud", "jti", "ver"]},
        )
        if not isinstance(claims["ver"], int):
            raise ValueError("token version is not an integer")
        return AccessToken(
            id=claims["jti"], user_id=uuid.UUID(claims["sub"]), version=claims["ver"],
            refused_after=datetime.fromtimestamp(claims["exp"], UTC) + CLOCK_TOLERANCE,
        )
    except (jwt.PyJWTError, ValueError) as exc:
        raise Unauthenticated("Invalid or expired token") from exc


def generate_api_key() -> tuple[str, str, str]:
    """Return (full_key, prefix, hash). Only prefix and hash are persisted."""
    prefix = secrets.token_hex(4)
    secret = secrets.token_urlsafe(32)
    full = f"{API_KEY_PREFIX}{prefix}.{secret}"
    return full, prefix, hash_api_key(full)


def hash_api_key(full_key: str) -> str:
    # API keys are high-entropy random values, so a fast hash is appropriate.
    return hashlib.sha256(full_key.encode()).hexdigest()


def parse_api_key_prefix(full_key: str) -> str | None:
    if not full_key.startswith(API_KEY_PREFIX) or "." not in full_key:
        return None
    return full_key[len(API_KEY_PREFIX) :].split(".", 1)[0]


def api_key_matches(full_key: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(full_key), stored_hash)

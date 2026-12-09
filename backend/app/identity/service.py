"""User, credential and session management."""

from __future__ import annotations

import logging
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core.config import Settings
from app.core.db import utcnow
from app.core.errors import Conflict, NotFound, Unauthenticated, ValidationFailed
from app.identity import security
from app.identity.models import ApiKey, Role, User
from app.identity.policy import Principal

log = logging.getLogger(__name__)

GROUP_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def to_principal(user: User, auth_method: str = "password") -> Principal:
    return Principal(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=Role(user.role),
        access_groups=tuple(user.access_groups or ()),
        auth_method=auth_method,
    )


def _validate_groups(groups: list[str]) -> list[str]:
    cleaned = sorted({g.strip().lower() for g in groups})
    bad = [g for g in cleaned if not GROUP_RE.match(g)]
    if bad:
        raise ValidationFailed("Invalid access group name", groups=bad)
    return cleaned


def authenticate_password(
    session: Session, settings: Settings, email: str, password: str
) -> tuple[User, str, int]:
    user = session.scalar(select(User).where(User.email == email.lower().strip()))
    ok = security.verify_password(password, user.password_hash if user else None)
    if not user or not ok or not user.is_active or user.role == Role.INTEGRATION:
        audit.record(
            session,
            Actor(id=user.id if user else None, type="user", label=email[:200]),
            "auth.login",
            "user",
            user.id if user else None,
            outcome="denied",
        )
        session.commit()
        raise Unauthenticated("Invalid credentials")
    token, ttl = security.create_access_token(settings, user.id, user.role)
    audit.record(session, to_principal(user).actor, "auth.login", "user", user.id)
    session.commit()
    return user, token, ttl


def principal_from_token(session: Session, settings: Settings, token: str) -> Principal:
    user_id = security.decode_access_token(settings, token)
    user = session.get(User, user_id)
    if not user or not user.is_active:
        raise Unauthenticated("Account disabled or unknown")
    return to_principal(user)


def principal_from_api_key(session: Session, full_key: str) -> Principal:
    prefix = security.parse_api_key_prefix(full_key)
    if not prefix:
        raise Unauthenticated("Malformed API key")
    key = session.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
    if not key or key.revoked_at or not security.api_key_matches(full_key, key.key_hash):
        raise Unauthenticated("Invalid API key")
    user = session.get(User, key.user_id)
    if not user or not user.is_active:
        raise Unauthenticated("Account disabled")
    key.last_used_at = utcnow()
    session.commit()
    return to_principal(user, auth_method="api_key")


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.email)))


def create_user(
    session: Session,
    actor: Actor,
    *,
    email: str,
    display_name: str,
    role: Role,
    access_groups: list[str],
    password: str | None,
) -> User:
    email = email.lower().strip()
    if session.scalar(select(User).where(User.email == email)):
        raise Conflict("A user with this email already exists")
    if role != Role.INTEGRATION and (not password or len(password) < 12):
        raise ValidationFailed("Interactive users need a password of at least 12 characters")
    user = User(
        email=email,
        display_name=display_name,
        role=role.value,
        access_groups=_validate_groups(access_groups),
        password_hash=security.hash_password(password) if password else None,
    )
    session.add(user)
    session.flush()
    audit.record(
        session,
        actor,
        "user.created",
        "user",
        user.id,
        details={"role": role.value, "access_groups": user.access_groups},
    )
    return user


def update_user(
    session: Session,
    actor: Actor,
    user_id: uuid.UUID,
    *,
    role: Role | None = None,
    access_groups: list[str] | None = None,
    is_active: bool | None = None,
) -> User:
    user = session.get(User, user_id)
    if not user:
        raise NotFound("User not found")
    before = {"role": user.role, "access_groups": list(user.access_groups), "active": user.is_active}
    if role is not None:
        user.role = role.value
    if access_groups is not None:
        user.access_groups = _validate_groups(access_groups)
    if is_active is not None:
        user.is_active = is_active
    after = {"role": user.role, "access_groups": list(user.access_groups), "active": user.is_active}
    audit.record(
        session, actor, "user.updated", "user", user.id, details={"before": before, "after": after}
    )
    return user


def create_api_key(session: Session, actor: Actor, user_id: uuid.UUID, name: str) -> str:
    user = session.get(User, user_id)
    if not user:
        raise NotFound("User not found")
    if user.role != Role.INTEGRATION:
        raise ValidationFailed("API keys can only be issued to integration clients")
    full, prefix, digest = security.generate_api_key()
    session.add(ApiKey(user_id=user.id, name=name, prefix=prefix, key_hash=digest))
    audit.record(
        session, actor, "api_key.created", "user", user.id, details={"prefix": prefix, "name": name}
    )
    return full


def ensure_user(
    session: Session,
    *,
    email: str,
    display_name: str,
    role: Role,
    access_groups: list[str],
    password: str | None,
) -> User:
    """Idempotent seeding helper used by the bootstrap command."""
    user = session.scalar(select(User).where(User.email == email))
    if user:
        return user
    return create_user(
        session,
        audit.SYSTEM,
        email=email,
        display_name=display_name,
        role=role,
        access_groups=access_groups,
        password=password,
    )

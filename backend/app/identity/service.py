"""User, credential and session management."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core.config import Settings
from app.core.db import utcnow
from app.core.errors import (
    Conflict,
    Forbidden,
    NoAccount,
    NotFound,
    TooManyRequests,
    Unauthenticated,
    ValidationFailed,
)
from app.identity import security, throttle
from app.identity.models import ApiKey, EndedSession, Role, User
from app.identity.oidc import CompanyIdentity
from app.identity.policy import AccessToken, Principal, is_group_name, normalize_group

log = logging.getLogger(__name__)


def to_principal(
    user: User, auth_method: str = "password", token: AccessToken | None = None
) -> Principal:
    return Principal(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=Role(user.role),
        access_groups=tuple(user.access_groups or ()),
        auth_method=auth_method,
        token=token,
    )


def _validate_groups(groups: list[str]) -> list[str]:
    cleaned = sorted({normalize_group(g) for g in groups})
    bad = [g for g in cleaned if not is_group_name(g)]
    if bad:
        raise ValidationFailed("Invalid access group name", groups=bad)
    return cleaned


def _may_use_password(settings: Settings, user: User) -> bool:
    if settings.oidc_issuer and user.oidc_issuer == settings.oidc_issuer:
        return False  # it would be a way around the company's second factor
    return settings.passwords_for_everyone or user.role == Role.ADMIN


def authenticate_password(
    session: Session, settings: Settings, email: str, password: str, address: str | None = None
) -> tuple[User, str, int]:
    """Check a password sign-in; `address` is the client's, for throttling."""
    if settings.passwords_for_nobody:
        raise Forbidden("Sign in with your company account. Passwords are turned off.")
    email = email.lower().strip()
    user = session.scalar(select(User).where(User.email == email))
    # Don't record an unknown email in the append-only audit log: users sometimes mistype a password there.
    actor = Actor(id=user.id if user else None, type="user", label=user.email if user else "unknown")
    wait = throttle.retry_after(session, settings, email, address)
    if wait is not None:
        # Refused before the password is checked: a locked account is no password oracle.
        audit.record(session, actor, "auth.login", "user", user.id if user else None,
                     outcome="denied", details={"reason": "locked"})
        session.commit()
        raise TooManyRequests("Too many failed sign-ins. Try again later.", retry_after_seconds=wait)
    ok = security.verify_password(password, user.password_hash if user else None)
    # Answered like a wrong password: whoever guessed it doesn't learn that it was right.
    allowed = not user or _may_use_password(settings, user)
    if not user or not ok or not allowed or not user.is_active or user.role == Role.INTEGRATION:
        audit.record(session, actor, "auth.login", "user", user.id if user else None, outcome="denied",
                     details=None if allowed else {"reason": "company account required"})
        for lock in throttle.record_failure(session, settings, email, address):
            audit.record(session, actor, "auth.locked", "user", user.id if user else None,
                         outcome="denied", details={"scope": lock.scope, "seconds": lock.seconds})
            log.warning("sign-in locked", extra={"scope": lock.scope})
        session.commit()
        raise Unauthenticated("Invalid credentials")
    throttle.clear_account(session, settings, email)
    token, ttl = security.create_access_token(settings, user.id, user.role, user.token_version)
    audit.record(session, to_principal(user).actor, "auth.login", "user", user.id)
    session.commit()
    return user, token, ttl


def authenticate_company(
    session: Session, settings: Settings, who: CompanyIdentity
) -> tuple[User, str, int]:
    """Sign in the AURORA user this company account belongs to."""
    user = session.scalar(select(User).where(
        User.oidc_issuer == who.issuer, User.oidc_subject == who.subject))
    if not user and who.verified_email:
        user = _connect_by_email(session, who)
    if not user or not user.is_active or user.role == Role.INTEGRATION:
        label = user.email if user else who.verified_email or "company account"
        audit.record(session, Actor(id=user.id if user else None, type="user", label=label[:200]),
                     "auth.login", "user", user.id if user else None, outcome="denied",
                     details={"method": "company", "reason": "disabled" if user else "no account"})
        session.commit()
        raise NoAccount("Your company account has no access to AURORA. Ask an administrator.")
    token, ttl = security.create_access_token(settings, user.id, user.role, user.token_version)
    audit.record(session, to_principal(user).actor, "auth.login", "user", user.id,
                 details={"method": "company"})
    session.commit()
    return user, token, ttl


def _connect_by_email(session: Session, who: CompanyIdentity) -> User | None:
    """The first sign-in with a company account. From then on only its permanent id counts, so an
    address that is given to somebody else doesn't open this user's account."""
    user = session.scalar(select(User).where(User.email == who.verified_email).with_for_update())
    if not user or not user.is_active or user.role == Role.INTEGRATION:
        return None
    if user.oidc_issuer == who.issuer:
        return user if user.oidc_subject == who.subject else None
    _connect(session, to_principal(user).actor, user, who.issuer, who.subject)
    return user


def _connect(session: Session, actor: Actor, user: User, issuer: str | None, subject: str | None) -> None:
    user.oidc_issuer, user.oidc_subject = issuer, subject
    # Sessions begun with the other way of signing in end.
    end_sessions(session, actor, user,
                 "user.company_account_connected" if subject else "user.company_account_disconnected")
    try:
        session.flush()
    except IntegrityError as exc:  # connected with somebody else at the same moment
        session.rollback()
        raise Conflict("Another user is connected with this company account") from exc


def set_company_account(
    session: Session, settings: Settings, actor: Actor, user_id: uuid.UUID, subject: str | None
) -> User:
    """Connect a user with a company account by its permanent id, or disconnect them (None)."""
    user = session.get(User, user_id)
    if not user:
        raise NotFound("User not found")
    if subject is None:
        if user.oidc_subject:
            _connect(session, actor, user, None, None)
        return user
    if not settings.oidc_issuer:
        raise ValidationFailed("Signing in with a company account isn't set up")
    if user.role == Role.INTEGRATION:
        raise ValidationFailed("Integration clients use API keys")
    owner = session.scalar(select(User).where(
        User.oidc_issuer == settings.oidc_issuer, User.oidc_subject == subject))
    if owner and owner.id != user.id:
        raise Conflict("Another user is connected with this company account")
    _connect(session, actor, user, settings.oidc_issuer, subject)
    return user


def principal_from_token(session: Session, settings: Settings, encoded: str) -> Principal:
    token = security.decode_access_token(settings, encoded)
    user = session.get(User, token.user_id)
    if not user or not user.is_active:
        raise Unauthenticated("Account disabled or unknown")
    if user.role == Role.INTEGRATION:
        raise Unauthenticated("Integration clients use API keys")
    if token.version != user.token_version or session.get(EndedSession, token.id):
        raise Unauthenticated("Session ended")
    return to_principal(user, token=token)


def end_sessions(session: Session, actor: Actor, user: User, action: str) -> None:
    """Invalidate every access token issued to `user` so far."""
    user.token_version += 1
    audit.record(session, actor, action, "user", user.id)


def _own_session(principal: Principal) -> AccessToken:
    if not principal.token:
        raise ValidationFailed("Only a signed-in user can sign out; API keys are revoked by an administrator")
    return principal.token


def sign_out(session: Session, principal: Principal) -> None:
    """End the session this request came with; the user's other sessions go on."""
    token = _own_session(principal)
    session.execute(delete(EndedSession).where(EndedSession.expires_at < utcnow()))
    # Two sign-outs at the same time (a double click) are one.
    session.execute(insert(EndedSession).values(token_id=token.id, expires_at=token.refused_after)
                    .on_conflict_do_nothing())
    audit.record(session, principal.actor, "auth.logout", "user", principal.id)


def sign_out_everywhere(session: Session, principal: Principal) -> None:
    _own_session(principal)
    end_sessions(session, principal.actor, session.get(User, principal.id), "auth.logout_everywhere")


def revoke_sessions(session: Session, actor: Actor, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id)
    if not user:
        raise NotFound("User not found")
    end_sessions(session, actor, user, "user.sessions_revoked")
    return user


def unlock(session: Session, settings: Settings, actor: Actor, user_id: uuid.UUID) -> User:
    """Lift a lock on the account before it expires. Address locks only expire."""
    user = session.get(User, user_id)
    if not user:
        raise NotFound("User not found")
    was_locked = throttle.clear_account(session, settings, user.email)
    audit.record(session, actor, "user.unlocked", "user", user.id, details={"was_locked": was_locked})
    return user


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
    if user.role != Role.INTEGRATION:
        # A key never expires and skips the sign-in, so it must not carry a person's rights.
        raise Unauthenticated("Only integration clients use API keys")
    # Debounce last_used_at writes so concurrent integration polling does not contend on the key row.
    now = utcnow()
    if key.last_used_at is None or now - key.last_used_at >= timedelta(minutes=5):
        key.last_used_at = now
        session.commit()
    return to_principal(user, auth_method="api_key")


def account_locks(session: Session, settings: Settings, emails: list[str]) -> dict:
    return throttle.account_locks(session, settings, emails)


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
    password_required: bool = True,
) -> User:
    email = email.lower().strip()
    if session.scalar(select(User).where(User.email == email)):
        raise Conflict("A user with this email already exists")
    if role != Role.INTEGRATION and (password or password_required) and len(password or "") < 12:
        raise ValidationFailed("Interactive users need a password of at least 12 characters")
    user = User(
        email=email,
        display_name=display_name,
        role=role.value,
        access_groups=_validate_groups(access_groups),
        password_hash=security.hash_password(password) if password else None,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:  # created at the same moment by another request
        session.rollback()
        raise Conflict("A user with this email already exists") from exc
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
        if (role == Role.INTEGRATION) != (user.role == Role.INTEGRATION):
            # Its API keys or its password and sessions would go over to the other kind of account.
            raise ValidationFailed("A person's account can't become an integration client, or the other "
                                   "way round. Create a new user instead")
        user.role = role.value
    if access_groups is not None:
        user.access_groups = _validate_groups(access_groups)
    if is_active is not None:
        if user.is_active and not is_active:
            # Its tokens would otherwise work again if the account were reactivated.
            user.token_version += 1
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


def list_api_keys(session: Session, user_id: uuid.UUID) -> list[ApiKey]:
    if not session.get(User, user_id):
        raise NotFound("User not found")
    return list(session.scalars(
        select(ApiKey).where(ApiKey.user_id == user_id).order_by(ApiKey.created_at.desc(), ApiKey.id)))


def revoke_api_key(session: Session, actor: Actor, key_id: uuid.UUID) -> ApiKey:
    key = session.get(ApiKey, key_id, with_for_update=True)
    if not key:
        raise NotFound("API key not found")
    if key.revoked_at is None:
        key.revoked_at = utcnow()
        audit.record(session, actor, "api_key.revoked", "user", key.user_id,
                     details={"prefix": key.prefix, "name": key.name})
    return key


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

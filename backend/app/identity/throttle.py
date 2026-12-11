"""Login throttling: failed sign-ins lock an account or a client address for a while.

Counts live in PostgreSQL (`login_throttle`), which every login already needs, so a Redis
outage can't lock everyone out. Each row is keyed by an HMAC of the email or address, so
neither is stored. An unknown email counts and locks like a real one: a lock reveals
nothing about which accounts exist.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import utcnow
from app.identity.models import LoginThrottle

ACCOUNT = "account"
ADDRESS = "address"


def key(settings: Settings, scope: str, value: str) -> str:
    secret = hashlib.sha256(b"aurora-login-throttle:" + settings.signing_secret().encode()).digest()
    return hmac.new(secret, f"{scope}:{value}".encode(), hashlib.sha256).hexdigest()


def account_key(settings: Settings, email: str) -> str:
    return key(settings, ACCOUNT, email.lower().strip())


def _limits(settings: Settings) -> dict[str, int]:
    return {ACCOUNT: settings.login_max_failures_per_account,
            ADDRESS: settings.login_max_failures_per_address}


def _keys(settings: Settings, email: str, address: str | None) -> dict[str, str]:
    keys = {ACCOUNT: account_key(settings, email)}
    if address:
        keys[ADDRESS] = key(settings, ADDRESS, address)
    return {scope: k for scope, k in keys.items() if _limits(settings)[scope] > 0}


def retry_after(session: Session, settings: Settings, email: str, address: str | None) -> int | None:
    """Seconds until the account and the address are both unlocked, or None if neither is."""
    keys = list(_keys(settings, email, address).values())
    if not keys:
        return None
    until = session.scalar(select(func.max(LoginThrottle.locked_until)).where(
        LoginThrottle.key.in_(keys), LoginThrottle.locked_until > utcnow()))
    return max(1, int((until - utcnow()).total_seconds()) + 1) if until else None


@dataclass(frozen=True)
class Lock:
    scope: str
    seconds: int


def record_failure(session: Session, settings: Settings, email: str, address: str | None) -> list[Lock]:
    """Count one failed sign-in; return the locks it started."""
    now = utcnow()
    window = timedelta(minutes=settings.login_failure_window_minutes)
    lockout = timedelta(minutes=settings.login_lockout_minutes)
    session.execute(delete(LoginThrottle).where(
        LoginThrottle.window_started_at < now - window,
        (LoginThrottle.locked_until.is_(None)) | (LoginThrottle.locked_until < now)))
    started = []
    for scope, k in _keys(settings, email, address).items():
        expired = LoginThrottle.window_started_at < now - window
        stmt = insert(LoginThrottle).values(key=k, scope=scope, window_started_at=now, failures=1)
        stmt = stmt.on_conflict_do_update(index_elements=[LoginThrottle.key], set_={
            "window_started_at": case((expired, now), else_=LoginThrottle.window_started_at),
            "failures": case((expired, 1), else_=LoginThrottle.failures + 1),
        }).returning(LoginThrottle.failures)
        failures = session.execute(stmt).scalar_one()
        if failures >= _limits(settings)[scope]:
            # Start the lock and a fresh count: after it, the next failures count anew.
            session.execute(update(LoginThrottle).where(LoginThrottle.key == k).values(
                locked_until=now + lockout, failures=0, window_started_at=now))
            started.append(Lock(scope, int(lockout.total_seconds())))
    return started


def clear_account(session: Session, settings: Settings, email: str) -> bool:
    """Forget an account's failures and lift its lock. True if it was locked."""
    k = account_key(settings, email)
    locked = session.scalar(select(LoginThrottle.locked_until).where(
        LoginThrottle.key == k, LoginThrottle.locked_until > utcnow())) is not None
    session.execute(delete(LoginThrottle).where(LoginThrottle.key == k))
    return locked


def account_locks(session: Session, settings: Settings, emails: list[str]) -> dict[str, object]:
    """email -> locked_until, for the accounts locked now."""
    by_key = {account_key(settings, e): e for e in emails}
    rows = session.execute(select(LoginThrottle.key, LoginThrottle.locked_until).where(
        LoginThrottle.key.in_(list(by_key)), LoginThrottle.locked_until > utcnow())) if by_key else []
    return {by_key[k]: until for k, until in rows}

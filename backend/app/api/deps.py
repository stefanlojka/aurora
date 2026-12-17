from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from functools import lru_cache

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_session_factory
from app.core.errors import Forbidden, Overloaded, Unauthenticated
from app.core.storage import ObjectStorage, get_storage
from app.identity import service as identity
from app.identity.policy import Permission, Principal

MAX_WAIT_SECONDS = 10.0  # for a turn; nginx gives up on a request after 60
# Password checks at the same time. Each takes 64 MiB on purpose (Argon2), and the sign-in is open
# to everyone: without a limit it could use up the container's memory and all database turns.
PASSWORD_CHECKS = 3


@lru_cache
def _turns() -> asyncio.Semaphore:
    return asyncio.Semaphore(get_settings().db_pool_size)


@lru_cache
def _password_turns() -> asyncio.Semaphore:
    return asyncio.Semaphore(PASSWORD_CHECKS)


async def _wait_for(turns: asyncio.Semaphore) -> None:
    try:
        await asyncio.wait_for(turns.acquire(), MAX_WAIT_SECONDS)
    except TimeoutError:
        raise Overloaded("AURORA is busy. Try again in a moment.", retry_after_seconds=5) from None


@lru_cache
def _download_turns() -> asyncio.Semaphore:
    return asyncio.Semaphore(max(1, get_settings().db_pool_size // 2))


async def password_turn() -> AsyncIterator[None]:
    """Comes before the database's turn, so that waiting sign-ins take none from other requests."""
    turns = _password_turns()
    await _wait_for(turns)
    try:
        yield
    finally:
        turns.release()


async def database_turn() -> AsyncIterator[None]:
    """Let in only as many requests as there are database connections.

    A request keeps its connection from the sign-in check to the end, and needs a free thread for
    each step in between. Without this limit, many requests at once lock each other up: those with
    a connection wait for a thread, and every thread waits for a connection.
    """
    turns = _turns()
    await _wait_for(turns)
    try:
        yield
    finally:
        turns.release()


async def download_turn() -> AsyncIterator[None]:
    """For operations touching object storage (downloads, uploads, deletes), which can be slow or
    hang. It comes before the database's turn, so storage work never takes all database turns."""
    turns = _download_turns()
    await _wait_for(turns)
    try:
        yield
    finally:
        turns.release()


storage_turn = download_turn


def unqueued_db() -> Iterator[Session]:
    """A session without waiting for a turn, for the metrics: they matter most under load."""
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db(_turn: None = Depends(database_turn)) -> Iterator[Session]:
    """One session per request, rolled back on error."""
    yield from unqueued_db()


def settings_dep() -> Settings:
    return get_settings()


def storage_dep() -> ObjectStorage:
    return get_storage()


def current_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> Principal:
    if x_api_key:
        principal = identity.principal_from_api_key(session, x_api_key)
    elif authorization and authorization.lower().startswith("bearer "):
        principal = identity.principal_from_token(session, settings, authorization[7:].strip())
    else:
        raise Unauthenticated("Authentication required")
    request.state.principal_id = str(principal.id)
    return principal


def requires(permission: Permission):
    def checker(principal: Principal = Depends(current_principal)) -> Principal:
        if not principal.has(permission):
            raise Forbidden("Missing permission", permission=permission.value)
        return principal

    return checker

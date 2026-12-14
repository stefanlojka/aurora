from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from functools import lru_cache

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_session_factory
from app.core.errors import Forbidden, Overloaded, Unauthenticated
from app.core.queue import CeleryDispatcher, Dispatcher
from app.core.storage import ObjectStorage, get_storage
from app.identity import service as identity
from app.identity.policy import Permission, Principal

MAX_WAIT_SECONDS = 10.0  # for a turn; nginx gives up on a request after 60


@lru_cache
def _turns() -> asyncio.Semaphore:
    return asyncio.Semaphore(get_settings().db_pool_size)


async def database_turn() -> AsyncIterator[None]:
    """Let in only as many requests as there are database connections.

    A request keeps its connection from the sign-in check to the end, and needs a free thread for
    each step in between. Without this limit, many requests at once lock each other up: those with
    a connection wait for a thread, and every thread waits for a connection.
    """
    turns = _turns()
    try:
        await asyncio.wait_for(turns.acquire(), MAX_WAIT_SECONDS)
    except TimeoutError:
        raise Overloaded("AURORA is busy. Try again in a moment.", retry_after_seconds=5) from None
    try:
        yield
    finally:
        turns.release()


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


def dispatcher_dep() -> Dispatcher:
    return CeleryDispatcher()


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

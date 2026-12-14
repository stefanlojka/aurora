"""Many requests at once: they wait for their turn, and never for each other."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api import deps
from app.core.db import SPARE_CONNECTIONS
from app.main import create_app

pytestmark = pytest.mark.integration

CONNECTIONS = 3


@pytest.fixture
def turns(monkeypatch, database) -> asyncio.Semaphore:
    """The API's own sessions, on a small pool, with as many turns as connections."""
    engine = create_engine(database, pool_size=CONNECTIONS, max_overflow=SPARE_CONNECTIONS, pool_timeout=5)
    turns = asyncio.Semaphore(CONNECTIONS)
    monkeypatch.setattr(deps, "get_session_factory", lambda: lambda: Session(engine))
    monkeypatch.setattr(deps, "_turns", lambda: turns)
    yield turns
    engine.dispose()


def send(requests) -> list[httpx.Response]:
    """All of them at the same time, in one event loop, as in the API's process."""
    async def go():
        transport = httpx.ASGITransport(create_app(), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://api", timeout=60) as api:
            return await asyncio.gather(*(api.get(path, headers=headers) for path, headers in requests))

    return asyncio.run(go())


def test_more_requests_than_threads_and_connections_are_all_answered(turns, auth):
    """Each needs a connection twice, with a wait for a thread in between. The API has 40 threads."""
    started = time.monotonic()
    answers = send([("/api/v1/documents", auth("finance"))] * 120)
    assert {r.status_code for r in answers} == {200}
    assert time.monotonic() - started < 30


def test_a_refused_request_gives_its_turn_back(turns, auth):
    missing = ("/api/v1/documents/00000000-0000-0000-0000-000000000000", auth("finance"))
    answers = send([missing, ("/api/v1/documents", {})] * CONNECTIONS)
    assert {r.status_code for r in answers} == {404, 401}
    assert turns._value == CONNECTIONS


def test_waiting_ends_with_a_clear_answer_and_the_metrics_still_work(turns, auth, monkeypatch):
    monkeypatch.setattr(deps, "MAX_WAIT_SECONDS", 0.05)
    turns._value = 0  # all taken
    busy, metrics, ready = send([
        ("/api/v1/documents", auth("finance")), ("/metrics", {}), ("/health/ready", {})])
    assert (busy.status_code, busy.json()["error"], busy.headers["Retry-After"]) == (503, "overloaded", "5")
    assert 'aurora_dependency_up{dependency="database"} 1.0' in metrics.text
    assert ready.json()["checks"]["database"] == "ok"
    assert turns._value == 0  # what it never got isn't given back

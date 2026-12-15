"""Many requests at once: they wait for their turn, and never for each other."""

from __future__ import annotations

import asyncio
import functools
import threading
import time

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api import deps
from app.core.db import SPARE_CONNECTIONS
from app.core.storage import get_storage
from app.main import create_app
from tests.integration.helpers import upload

pytestmark = pytest.mark.integration

CONNECTIONS = 3


@pytest.fixture
def turns(monkeypatch, database) -> asyncio.Semaphore:
    """The API's own sessions, on a small pool, with as many turns as connections."""
    engine = create_engine(database, pool_size=CONNECTIONS, max_overflow=SPARE_CONNECTIONS, pool_timeout=5)
    turns = asyncio.Semaphore(CONNECTIONS)
    monkeypatch.setattr(deps, "get_session_factory", lambda: sessionmaker(engine, expire_on_commit=False, autoflush=False))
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


def test_many_sign_ins_check_few_passwords_at_once_and_leave_turns_free(turns, monkeypatch, users):
    """Each check takes 64 MiB and is open to everyone."""
    lock, running, most, free = threading.Lock(), 0, 0, []

    def check(*_args):
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.1)
        free.append(turns._value)
        with lock:
            running -= 1
        return False

    monkeypatch.setattr(deps, "_password_turns", functools.lru_cache(lambda: asyncio.Semaphore(2)))
    monkeypatch.setattr("app.identity.security.verify_password", check)

    async def go():
        transport = httpx.ASGITransport(create_app(), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://api", timeout=60) as api:
            return await asyncio.gather(*(
                api.post("/api/v1/auth/token", json={"email": f"p{n}@aurora.example", "password": "x"})
                for n in range(8)))

    assert {r.status_code for r in asyncio.run(go())} == {401}
    assert most == 2
    assert min(free) >= CONNECTIONS - 2


def test_slow_downloads_leave_turns_and_connections_for_others(turns, auth, client, session, monkeypatch):
    doc_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    reading, release = threading.Semaphore(0), threading.Event()

    class SlowStorage:
        buckets = get_storage().buckets

        def get(self, bucket, key):
            reading.release()
            assert release.wait(20)
            return b"pdf"

    monkeypatch.setattr(deps, "get_storage", SlowStorage)
    monkeypatch.setattr(deps, "_download_turns", functools.lru_cache(lambda: asyncio.Semaphore(2)))
    waiting = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                   "AND state LIKE 'idle in transaction%' AND query LIKE '%documents%' AND pid <> pg_backend_pid()")

    async def go():
        transport = httpx.ASGITransport(create_app(), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://api", timeout=60) as api:
            downloads = [asyncio.create_task(api.get(f"/api/v1/documents/{doc_id}/content",
                                                     headers=auth("finance"))) for _ in range(6)]
            for _ in range(2):
                assert await asyncio.to_thread(reading.acquire, True, 10)
            assert session.scalar(waiting) == 0  # no connection waits for the storage
            other = await api.get("/api/v1/documents", headers=auth("finance"))
            release.set()
            return other, await asyncio.gather(*downloads)

    auth("finance")
    other, downloads = asyncio.run(go())
    assert other.status_code == 200
    assert {(r.status_code, r.content) for r in downloads} == {(200, b"pdf")}
    assert turns._value == CONNECTIONS

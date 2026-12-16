"""What Prometheus reads from the API (GET /metrics)."""

from __future__ import annotations

import os
import re
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.deps import unqueued_db
from app.core.storage import ObjectStorage
from app.documents.models import DocumentStatus
from tests.integration.helpers import upload

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


def read(text: str) -> dict[str, float]:
    """`name{labels}` -> value."""
    return {name: float(value) for name, value in re.findall(r"^([^#\s]\S*(?:\{[^}]*\})?) (\S+)$", text, re.M)}


def scrape(client) -> dict[str, float]:
    response = client.get("/metrics")
    assert response.status_code == 200, response.text
    return read(response.text)


def status(value: str) -> str:
    return f'aurora_documents_by_status{{status="{value}"}}'


def up(dependency: str) -> str:
    return f'aurora_dependency_up{{dependency="{dependency}"}}'


def test_a_status_without_documents_is_zero_again(client, auth):
    """The last one's number used to stay until the API was restarted."""
    document = upload(client, auth("admin"), "invoice-digital.pdf").json()["document"]
    before = scrape(client)
    assert {status(s.value) for s in DocumentStatus} <= before.keys()
    assert (before[status(document["status"])], before[status("FAILED")]) == (1, 0)
    assert before["aurora_oldest_pending_job_age_seconds"] > 0
    r = client.post(f"/api/v1/documents/{document['id']}/delete", json={"reason": "test"}, headers=auth("admin"))
    assert r.status_code == 200, r.text
    after = scrape(client)
    assert (after[status(document["status"])], after["aurora_oldest_pending_job_age_seconds"]) == (0, 0)


def test_everything_reachable(client):
    found = scrape(client)
    assert [found[up(name)] for name in ("database", "storage")] == [1, 1]
    assert up("queue") not in found  # the queue is in the database
    assert found["aurora_oldest_pending_job_age_seconds"] == 0


def test_the_backlog_is_the_stages_ready_for_a_worker(client, auth, session):
    """Counted in the job queue (the stage table): waiting for a retry or for OCR isn't ready."""
    for name in ("invoice-digital.pdf", "contract-service-agreement.pdf"):
        assert upload(client, auth("admin"), name).status_code == 202
    found = scrape(client)
    assert (found['aurora_queue_depth{queue="ocr"}'], found['aurora_queue_depth{queue="inference"}']) == (2, 0)


def test_the_counters_are_served_while_the_database_is_down(client):
    """They hold the failed requests, which matter most now."""
    client.get("/health/live")
    engine = create_engine("postgresql+psycopg://nobody:x@127.0.0.1:1/none")
    client.app.dependency_overrides[unqueued_db] = lambda: Session(engine)
    found = scrape(client)
    assert found[up("database")] == 0
    assert not [name for name in found
                if name.startswith(("aurora_documents_by_status", "aurora_oldest", "aurora_queue_depth"))]
    assert found['aurora_http_requests_total{method="GET",route="/health/live",status="200"}'] >= 1


def test_the_backlog_is_counted_while_the_storage_is_down(client, monkeypatch):
    monkeypatch.setattr(ObjectStorage, "ping", lambda self: False)
    found = scrape(client)
    assert [found[up(name)] for name in ("database", "storage")] == [1, 0]
    assert found['aurora_queue_depth{queue="ocr"}'] == 0
    assert found[status("FAILED")] == 0


def test_several_processes_count_together(database, storage, tmp_path):
    """Started as in the image. Whichever process is asked, the answer is the sum."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    counts = tmp_path / "counts"
    counts.mkdir()
    (counts / "counter_1.db").write_text("left over from a previous run")
    certificate, key = tmp_path / "public.crt", tmp_path / "private.key"
    subprocess.run(  # noqa: S603
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=api",  # noqa: S607
         "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(certificate)],
        check=True, capture_output=True)
    trusted = ssl.create_default_context(cafile=certificate)
    env = os.environ | {
        "AURORA_API_PROCESSES": "2", "PROMETHEUS_MULTIPROC_DIR": str(counts),
        "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
        "PYTHONPATH": f"{ROOT / 'backend'}:{ROOT}"}
    log = (tmp_path / "log").open("w+")
    api = subprocess.Popen(  # noqa: S603 - the project's own script
        [str(ROOT / "scripts/start-api.sh"), "--host", "127.0.0.1", "--port", str(port),
         "--ssl-certfile", str(certificate), "--ssl-keyfile", str(key)],
        env=env, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    try:
        url = f"https://127.0.0.1:{port}"
        deadline = time.monotonic() + 60
        sent = 0
        # Until both have answered: each request is a new connection, which either may accept.
        while len({f.name for f in counts.glob("counter_*.db")}) < 2 or sent < 20:
            assert time.monotonic() < deadline and api.poll() is None, Path(log.name).read_text()
            try:
                sent += httpx.get(f"{url}/health/live", verify=trusted).status_code == 200
            except httpx.TransportError:
                time.sleep(0.2)
        name = 'aurora_http_requests_total{method="GET",route="/health/live",status="200"}'
        assert {read(httpx.get(f"{url}/metrics", verify=trusted).text)[name] for _ in range(10)} == {sent}
    finally:
        api.terminate()
        api.wait(15)
        log.close()

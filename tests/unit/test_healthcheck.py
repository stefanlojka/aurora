"""The workers' container health check (workers/healthcheck.py)."""

import http.server
import threading
import time
from pathlib import Path

import pytest
import yaml

from workers import healthcheck

ROOT = Path(__file__).resolve().parents[2]
WORKERS = ("worker-ocr", "worker-inference", "worker-maintenance")


@pytest.fixture
def metrics(monkeypatch):
    """A metrics endpoint serving whatever text the test puts in `page`."""
    page = {"text": ""}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(page["text"].encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("WORKER_METRICS_PORT", str(server.server_port))
    yield page
    server.shutdown()
    server.server_close()


def _heartbeat(age: float) -> str:
    return ("# TYPE aurora_worker_last_heartbeat_timestamp gauge\n"
            f'aurora_worker_last_heartbeat_timestamp{{worker="w"}} {time.time() - age!r}\n')


def test_a_worker_is_healthy_while_its_heartbeat_is_recent(metrics):
    metrics["text"] = _heartbeat(age=20)
    assert healthcheck.main(["worker"]) == 0
    metrics["text"] = _heartbeat(age=healthcheck.MAX_AGE_SECONDS + 10)
    assert healthcheck.main(["worker"]) == 1


def test_a_worker_without_a_heartbeat_or_an_endpoint_is_unhealthy(metrics, monkeypatch):
    assert healthcheck.main(["worker"]) == 1  # the endpoint answers, but no heartbeat yet
    monkeypatch.setenv("WORKER_METRICS_PORT", "1")  # nothing listens: still starting, or crashed
    assert healthcheck.main(["worker"]) == 1
    monkeypatch.delenv("WORKER_METRICS_PORT")
    assert healthcheck.main(["worker"]) == 1


def test_the_heartbeat_is_read_from_the_metric_the_workers_write(metrics):
    from prometheus_client import CollectorRegistry, generate_latest

    from app.core.metrics import WORKER_HEARTBEAT

    WORKER_HEARTBEAT.labels(worker="test").set_to_current_time()
    registry = CollectorRegistry()
    registry.register(WORKER_HEARTBEAT)
    metrics["text"] = generate_latest(registry).decode()
    assert healthcheck.main(["worker"]) == 0


def test_an_unknown_kind_is_a_usage_error():
    assert healthcheck.main([]) == 64
    assert healthcheck.main(["api"]) == 64
    assert healthcheck.main(["scheduler"]) == 64  # gone: the maintenance worker runs the timetable


def test_every_worker_has_a_health_check():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    for name in WORKERS:
        assert services[name]["healthcheck"]["test"][-2:] == ["workers.healthcheck", "worker"]
        assert "WORKER_METRICS_PORT" in services[name]["environment"]

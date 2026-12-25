"""Who can reach whom in docker-compose.yml (ADR 0013)."""

from __future__ import annotations

from pathlib import Path

import yaml

COMPOSE = yaml.safe_load((Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]
WORKERS = {"worker-ocr", "worker-inference", "worker-maintenance"}


def reachable(name: str) -> set[str]:
    own = set(SERVICES[name]["networks"])
    return {other for other, s in SERVICES.items() if other != name and own & set(s.get("networks", []))}


def test_every_service_has_its_networks_and_only_the_certificate_job_has_none():
    assert {name for name, s in SERVICES.items() if "networks" not in s} == {"certs"}
    assert SERVICES["certs"]["network_mode"] == "none"


def test_the_workers_reach_no_internet_and_only_what_they_need():
    for name in {*WORKERS, "backup"}:
        assert all((COMPOSE["networks"][n] or {}).get("internal") for n in SERVICES[name]["networks"]), name
        # Prometheus has to be on their network to read their metrics.
        assert reachable(name) == {
            "postgres", "minio", "prometheus", "backup", "worker-suggestions", *WORKERS} - {name}


def test_only_the_suggestions_worker_has_a_way_out_for_the_language_model():
    assert SERVICES["worker-suggestions"]["networks"] == ["workers", "llm"]
    assert not (COMPOSE["networks"]["llm"] or {}).get("internal")
    assert {name for name, s in SERVICES.items() if "llm" in s.get("networks", [])} == {"worker-suggestions"}


def test_the_web_server_reaches_only_the_api():
    assert reachable("web") == {"api"}


def test_prometheus_reaches_everything_it_reads():
    config = Path(__file__).resolve().parents[2] / "infrastructure/monitoring/prometheus/prometheus.yml"
    jobs = yaml.safe_load(config.read_text())["scrape_configs"]
    targets = {t.split(":")[0] for job in jobs for c in job.get("static_configs", []) for t in c["targets"]}
    targets |= {name for job in jobs for c in job.get("dns_sd_configs", []) for name in c["names"]}
    assert targets <= reachable("prometheus")


def test_every_long_running_service_is_limited_watched_and_hardened():
    for name, service in SERVICES.items():
        assert "no-new-privileges:true" in service["security_opt"], name
        # PostgreSQL's image starts as root, to give the data folder to its own user.
        assert name == "postgres" or (service["cap_drop"] == ["ALL"] and service["read_only"]), name
        assert "cap_add" not in service or (name, service["cap_add"]) == ("certs", ["CHOWN"]), name
        if service.get("restart") != "no":
            assert service["healthcheck"] and service["logging"], name
            assert service["deploy"]["resources"]["limits"]["memory"], name


def test_the_database_and_the_storage_keep_a_network_whose_ports_can_be_published():
    """Docker opens no published port for a container on internal networks only: PostgreSQL's and
    MinIO's ports on 127.0.0.1 (tests, runbook) would silently stop answering."""
    for name in ("postgres", "minio"):
        assert SERVICES[name].get("ports"), name
        assert not all((COMPOSE["networks"][n] or {}).get("internal") for n in SERVICES[name]["networks"]), name

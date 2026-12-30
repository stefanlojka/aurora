"""CI's backend job runs the same infrastructure images as docker-compose.yml.

Dependabot updates docker-compose.yml and the Dockerfiles but not the workflow, so CI reads the
image from them.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
BACKEND = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]["backend"]


def _base(dockerfile: str) -> str:
    (line,) = [x for x in (ROOT / "infrastructure/docker" / dockerfile).read_text().splitlines() if x.startswith("FROM ")]
    return line.split()[1]


@pytest.mark.parametrize("name", ["postgres", "minio"])
def test_ci_starts_the_images_of_compose(name):
    """PostgreSQL's own image only removes gosu and runs as its user, so CI starts its base."""
    runs = [step.get("run", "") for step in BACKEND["steps"]]
    started = [run for run in runs if f"docker run -d --name {name} " in run]
    assert len(started) == 1
    image = COMPOSE[name]["image"]
    expected = _base(COMPOSE[name]["build"]["dockerfile"].rsplit("/", 1)[1]) if image.startswith("aurora/") else image
    line = next(x for x in started[0].splitlines() if x.startswith("image="))
    found = subprocess.run(["bash", "-c", f'{line}; echo "$image"'], cwd=ROOT,  # noqa: S603, S607
                           capture_output=True, text=True, check=True)
    assert found.stdout.strip() == expected
    assert '"$image"' in started[0]


def test_the_backup_client_has_the_servers_major_version():
    """An older pg_dump refuses a newer server, and Dependabot updates only the server's image."""
    server = re.match(r"postgres:(\d+)-", _base("postgres.Dockerfile")).group(1)
    client = re.search(r"postgresql-client-(\d+)", (ROOT / "infrastructure/docker/backup.Dockerfile").read_text())
    assert client.group(1) == server
    # The upgrade script moves the data to this version, so it has to be adapted with it.
    assert f"/var/lib/postgresql/{server}/new" in (ROOT / "scripts/upgrade-database.sh").read_text()


def test_ci_builds_and_scans_every_image_that_compose_builds():
    images = (yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]["images"])
    runs = "\n".join(step.get("run", "") for step in images["steps"])
    built = {s["image"].split(":")[0] for s in COMPOSE.values() if "build" in s}
    assert built
    for image in built:
        assert f"-t {image}:ci" in runs, image
        assert f" {image}:ci" in next(r for r in runs.splitlines() if "scan-images.sh aurora/" in r), image


def test_ci_loads_and_starts_every_worker_also_the_optional_one():
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]
    imports = next(s["run"] for s in jobs["images"]["steps"] if "can import what it runs" in s.get("name", ""))
    workers = [name.removeprefix("worker-") for name in COMPOSE if name.startswith("worker-")]
    assert "suggestions" in workers
    for worker in workers:
        image = COMPOSE[f"worker-{worker}"]["image"].split(":")[0]
        assert any(f"{image}:ci" in line and f"workers.{worker}.tasks" in line for line in imports.splitlines()), worker
    # `docker compose up` starts no service that has a profile: each needs a step of its own.
    e2e = "\n".join(s.get("run", "") for s in jobs["e2e"]["steps"])
    for name, service in COMPOSE.items():
        if name.startswith("worker-") and service.get("profiles"):
            (profile,) = service["profiles"]
            assert f"docker compose --profile {profile} up -d --wait --wait-timeout 300 {name}" in e2e, name


def test_the_ocr_check_expects_the_language_data_the_ocr_evaluation_recorded():
    import json
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import check_ocr_engine
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    recorded = json.loads((ROOT / "docs" / "evaluation" / "ocr-tesseract.json").read_text())["setup"]
    assert {k: check_ocr_engine.LANGUAGE_DATA[k] for k in recorded["language_data"]} == recorded["language_data"]


def test_the_scripts_and_the_certificate_job_use_the_python_image_of_the_dockerfiles():
    """Dependabot doesn't see the scripts, and updates the job apart from the images."""
    api = (ROOT / "infrastructure/docker/api.Dockerfile").read_text()
    image = next(line.split()[1] for line in api.splitlines() if line.startswith("FROM "))
    for name in ("lock_dependencies.sh", "check_alert_email.py"):
        assert image in (ROOT / "scripts" / name).read_text(), name
    assert COMPOSE["certs"]["image"] == image


def test_every_base_and_service_image_is_pinned_by_digest():
    dockerfiles = sorted((ROOT / "infrastructure" / "docker").glob("*.Dockerfile"))
    bases = [line.split()[1] for f in dockerfiles for line in f.read_text().splitlines()
             if line.startswith("FROM ") and not line.split()[1].startswith(("worker", "base"))]
    images = [s["image"] for s in COMPOSE.values() if "image" in s and not s["image"].startswith("aurora/")]
    assert bases and images
    for image in bases + images:
        assert "@sha256:" in image, image


@pytest.mark.parametrize("workflow", ["ci.yml", "audit.yml"])
def test_jobs_start_by_themselves_only_in_the_public_repository(workflow):
    """GitHub charges for every minute elsewhere. A job that needs a skipped one is skipped too."""
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / workflow).read_text())["jobs"]
    for name, job in jobs.items():
        assert job.get("needs") or job.get("if") == (
            "github.repository == 'stefanlojka/aurora' || github.event_name == 'workflow_dispatch'"), name


def test_system_packages_come_only_from_ubuntus_own_sources():
    """GitHub's machines also list Microsoft's and others' sources; one that fails stops the whole job."""
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]
    installing = []
    for name, job in jobs.items():
        runs = [step.get("run", "") for step in job["steps"]]
        first = next((i for i, run in enumerate(runs) if "apt-get" in run or "--with-deps" in run), None)
        if first is not None:
            installing.append(name)
            assert any("99ubuntu-only" in run for run in runs[:first]), name
    assert len(installing) == 3


def test_images_are_downloaded_without_the_machines_own_login():
    """GitHub's machines bring a Docker Hub login; when Docker Hub refuses it, every download fails."""
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]
    assert not [name for name, job in jobs.items() if "services" in job]  # downloaded before any step
    for name in ("backend", "images", "e2e", "failures"):
        runs = [step.get("run", "") for step in jobs[name]["steps"]]
        first = next(i for i, run in enumerate(runs)
                     if any(word in run for word in ("docker run", "docker build", "docker compose", "make failure-test")))
        assert "docker logout" in runs[:first], name

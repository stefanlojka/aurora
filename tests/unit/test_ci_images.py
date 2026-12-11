"""CI's backend job runs the same infrastructure images as docker-compose.yml.

Dependabot updates docker-compose.yml but not the workflow, so the two drift apart
unless a test holds them together.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
BACKEND = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]["backend"]


def test_ci_service_containers_match_compose():
    for name, service in BACKEND["services"].items():
        assert service["image"] == COMPOSE[name]["image"], name


def test_ci_minio_matches_compose():
    runs = [step.get("run", "") for step in BACKEND["steps"]]
    started = [run for run in runs if "docker run" in run and "minio" in run]
    assert len(started) == 1
    assert COMPOSE["minio"]["image"] in started[0]

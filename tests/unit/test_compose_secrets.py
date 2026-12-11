"""Which credentials each container gets (docker-compose.yml, infrastructure/minio/).

The OCR worker parses untrusted files, so it gets an explicit environment: every
non-secret setting by name, its own least-privilege credentials, and no other secret.
The other services keep .env but use their own object-storage user, not the root key.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]
POLICIES = ROOT / "infrastructure" / "minio" / "policies"

# Settings the OCR worker gets with a value of its own in docker-compose.yml.
OCR_EXPLICIT = {"service_name", "database_url", "redis_url", "s3_endpoint_url", "s3_access_key",
                "s3_secret_key"}
# Settings it must not get: secrets, and seeding (which would demand the demo password).
OCR_WITHHELD = {"ocr_db_password", "demo_password", "seed_demo_users", "jwt_secret"}
# .env entries that are secrets but not Settings fields.
OTHER_SECRETS = {"POSTGRES_PASSWORD", "GRAFANA_ADMIN_PASSWORD", "REDIS_PASSWORD",
                 "AURORA_API_S3_SECRET_KEY", "AURORA_INFERENCE_S3_SECRET_KEY",
                 "AURORA_MAINTENANCE_S3_SECRET_KEY"}


def env_name(field: str) -> str:
    return f"AURORA_{field.upper()}"


def test_the_ocr_worker_gets_no_env_file():
    assert "env_file" not in SERVICES["worker-ocr"]


def test_the_ocr_worker_gets_every_non_secret_setting_and_no_secret():
    env = SERVICES["worker-ocr"]["environment"]
    passed = {name for name, value in env.items() if value is None}
    expected = {env_name(f) for f in Settings.model_fields} - {
        env_name(f) for f in OCR_EXPLICIT | OCR_WITHHELD}
    # AURORA_OCR_CONCURRENCY is read by workers/start-prefork.sh, not by Settings.
    assert passed == expected | {"AURORA_OCR_CONCURRENCY"}, (
        "a new setting must be passed to the OCR worker by name, or listed in OCR_WITHHELD")
    for name in {env_name(f) for f in OCR_WITHHELD} | OTHER_SECRETS:
        assert name not in env


def test_the_ocr_worker_uses_its_own_credentials():
    env = SERVICES["worker-ocr"]["environment"]
    assert env["AURORA_DATABASE_URL"].startswith("postgresql+psycopg://aurora_ocr:${AURORA_OCR_DB_PASSWORD")
    assert "POSTGRES_PASSWORD" not in env["AURORA_DATABASE_URL"]
    assert env["AURORA_S3_ACCESS_KEY"] == "aurora-ocr"
    assert env["AURORA_S3_SECRET_KEY"].startswith("${AURORA_OCR_S3_SECRET_KEY")


@pytest.mark.parametrize("service, user, secret", [
    ("api", "aurora-api", "AURORA_API_S3_SECRET_KEY"),
    ("worker-inference", "aurora-inference", "AURORA_INFERENCE_S3_SECRET_KEY"),
    ("scheduler", "aurora-inference", "AURORA_INFERENCE_S3_SECRET_KEY"),
    ("worker-maintenance", "aurora-maintenance", "AURORA_MAINTENANCE_S3_SECRET_KEY"),
])
def test_services_use_their_own_storage_user_not_the_root_key(service, user, secret):
    env = SERVICES[service]["environment"]
    assert env["AURORA_S3_ACCESS_KEY"] == user
    assert env["AURORA_S3_SECRET_KEY"].startswith("${" + secret)


def test_only_minio_init_and_storage_users_hold_the_root_key():
    holders = set()
    for name, service in SERVICES.items():
        text = json.dumps(service.get("environment") or {})
        own_key = (service.get("environment") or {}).get("AURORA_S3_SECRET_KEY")
        if "${AURORA_S3_SECRET_KEY" in text or ("env_file" in service and own_key is None):
            holders.add(name)
    assert holders == {"minio", "init", "storage-users"}


def _grants() -> dict[tuple[str, str], set[str]]:
    grants: dict[tuple[str, str], set[str]] = {}
    for path in POLICIES.glob("*.json"):
        for statement in json.loads(path.read_text())["Statement"]:
            assert statement["Effect"] == "Allow"
            for resource in statement["Resource"]:
                bucket = re.fullmatch(r"arn:aws:s3:::([a-z-]+)(/\*)?", resource)
                assert bucket, resource
                target = bucket[1] + ("/*" if bucket[2] else "")
                grants.setdefault((path.stem, target), set()).update(statement["Action"])
    return grants


def test_storage_policies_grant_exactly_the_documented_access():
    # The defaults: the tests' own environment points at aurora-test-* buckets.
    originals, derived, models = (Settings.model_fields[f"s3_bucket_{kind}"].default
                                  for kind in ("originals", "derived", "models"))
    assert _grants() == {
        ("aurora-api", f"{originals}/*"): {"s3:GetObject", "s3:PutObject", "s3:DeleteObject"},
        ("aurora-api", f"{derived}/*"): {"s3:GetObject", "s3:DeleteObject"},
        ("aurora-api", originals): {"s3:ListBucket"},
        ("aurora-api", derived): {"s3:ListBucket"},
        ("aurora-ocr", f"{originals}/*"): {"s3:GetObject"},
        ("aurora-ocr", f"{derived}/*"): {"s3:PutObject"},
        ("aurora-inference", f"{derived}/*"): {"s3:GetObject"},
        ("aurora-inference", f"{models}/*"): {"s3:GetObject"},
        ("aurora-maintenance", originals): {"s3:ListBucket"},
        ("aurora-maintenance", derived): {"s3:ListBucket"},
        ("aurora-maintenance", f"{originals}/*"): {"s3:DeleteObject"},
        ("aurora-maintenance", f"{derived}/*"): {"s3:DeleteObject"},
    }


def test_every_policy_is_applied_by_the_setup_job():
    script = (ROOT / "infrastructure" / "minio" / "storage-users.sh").read_text()
    applied = set(re.findall(r"^apply (\S+) ", script, re.M))
    assert applied == {p.stem for p in POLICIES.glob("*.json")}

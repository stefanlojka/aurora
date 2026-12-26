"""Which credentials each container gets (docker-compose.yml, infrastructure/minio/).

Every service gets the non-secret settings by name plus the credentials it uses. Only the
one-shot `init` job gets the whole .env, without the language model's key.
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

# Settings that each service gets with a value of its own in docker-compose.yml, if at all.
EXPLICIT = {"service_name", "database_url", "s3_endpoint_url", "s3_access_key",
            "s3_secret_key", "jwt_secret", "oidc_client_secret", "certificate_addresses",
            "object_storage", "llm_api_key"}
# Settings only `init` gets: the roles' passwords, and seeding (which demands the demo password).
INIT_ONLY = {"api_db_password", "ocr_db_password", "inference_db_password", "maintenance_db_password",
             "backup_db_password", "suggestions_db_password", "demo_password", "seed_demo_users"}
WORKERS = {"worker-ocr": "ocr", "worker-inference": "inference", "worker-maintenance": "maintenance",
           "worker-suggestions": "suggestions"}
# Every credential in .env -> the services that may hold it.
HOLDERS = {
    "POSTGRES_PASSWORD": {"postgres", "init"},
    "AURORA_API_DB_PASSWORD": {"init", "api"},
    "AURORA_OCR_DB_PASSWORD": {"init", "worker-ocr"},
    "AURORA_INFERENCE_DB_PASSWORD": {"init", "worker-inference"},
    "AURORA_MAINTENANCE_DB_PASSWORD": {"init", "worker-maintenance"},
    "AURORA_S3_SECRET_KEY": {"minio", "storage-users", "init"},
    "AURORA_API_S3_SECRET_KEY": {"storage-users", "init", "api"},
    "AURORA_OCR_S3_SECRET_KEY": {"storage-users", "init", "worker-ocr"},
    "AURORA_INFERENCE_S3_SECRET_KEY": {"storage-users", "init", "worker-inference"},
    "AURORA_MAINTENANCE_S3_SECRET_KEY": {"storage-users", "init", "worker-maintenance"},
    # Optional: used only while a language model is connected.
    "AURORA_SUGGESTIONS_DB_PASSWORD": {"init", "worker-suggestions"},
    "AURORA_LLM_API_KEY": {"worker-suggestions"},
    # Optional: without them there is no backup account and no backup (`make backup-key`).
    "AURORA_BACKUP_DB_PASSWORD": {"init", "backup"},
    "AURORA_BACKUP_S3_SECRET_KEY": {"storage-users", "init", "backup"},
    "AURORA_JWT_SECRET": {"init", "api"},
    "AURORA_OIDC_CLIENT_SECRET": {"init", "api"},  # optional, so it is empty in .env.example
    "AURORA_DEMO_PASSWORD": {"init"},
    "GRAFANA_ADMIN_PASSWORD": {"init", "grafana"},
    "ALERT_SMTP_PASSWORD": {"init", "grafana"},  # optional, so it is empty in .env.example
}


def env_name(field: str) -> str:
    return f"AURORA_{field.upper()}"


def test_every_credential_reaches_only_the_services_that_use_it():
    example = (ROOT / ".env.example").read_text()
    credentials = set(re.findall(r"^([A-Z0-9_]+)=.*CHANGE-ME", example, re.M))
    credentials |= set(re.findall(r"^([A-Z0-9_]+_(?:PASSWORD|SECRET|API_KEY))=$", example, re.M))
    assert credentials == set(HOLDERS), "a new credential needs its holders listed here"
    for secret, expected in HOLDERS.items():
        holders = set()
        for name, service in SERVICES.items():
            env = service.get("environment") or {}
            text = json.dumps([env, service.get("command") or []])
            from_file = "env_file" in service and env.get(secret) != ""  # an empty value replaces the file's
            if from_file or "${" + secret + "}" in text or "${" + secret + ":" in text:
                holders.add(name)
        assert holders == expected, secret


@pytest.mark.parametrize("service", ["api", *WORKERS])
def test_each_service_gets_every_non_secret_setting_by_name(service):
    env = SERVICES[service]["environment"]
    passed = {name for name, value in env.items() if value is None}
    # Read by scripts/start-api.sh, not by Settings.
    passed -= {"AURORA_API_PROCESSES"}
    assert passed == {env_name(f) for f in Settings.model_fields} - {
        env_name(f) for f in EXPLICIT | INIT_ONLY}, (
        "a new setting must be added to x-settings, or listed as explicit or init-only here")
    assert not {env_name(f) for f in INIT_ONLY} & env.keys()


def test_only_the_api_can_sign_tokens():
    assert {s for s in SERVICES if "AURORA_JWT_SECRET" in (SERVICES[s].get("environment") or {})} == {"api"}


@pytest.mark.parametrize(("service", "name"), [("api", "api"), *WORKERS.items()])
def test_each_service_connects_as_its_own_database_role(service, name):
    url = SERVICES[service]["environment"]["AURORA_DATABASE_URL"]
    assert url.startswith(f"postgresql+psycopg://${{AURORA_{name.upper()}_DB_ROLE:-aurora_{name}}}:"
                          f"${{AURORA_{name.upper()}_DB_PASSWORD")
    assert Settings.model_fields[f"{name}_db_role"].default == f"aurora_{name}"


def test_the_suggestions_worker_is_optional_and_has_no_access_to_the_storage():
    service = SERVICES["worker-suggestions"]
    assert service["profiles"] == ["llm"]
    env = service["environment"]
    assert env["AURORA_OBJECT_STORAGE"] == "false"
    assert not {"AURORA_S3_ACCESS_KEY", "AURORA_S3_SECRET_KEY", "AURORA_S3_ENDPOINT_URL"} & env.keys()
    # Compose reads every variable, also for services it doesn't start.
    text = (ROOT / "docker-compose.yml").read_text()
    assert "${AURORA_SUGGESTIONS_DB_PASSWORD:-}" in text and "${AURORA_LLM_API_KEY:-}" in text
    # No other service gets the key: `init`, which has the whole .env, gets an empty one instead.
    assert {name: s["environment"]["AURORA_LLM_API_KEY"] for name, s in SERVICES.items()
            if "AURORA_LLM_API_KEY" in (s.get("environment") or {}) and name != "worker-suggestions"} == {"init": ""}
    assert SERVICES["init"]["env_file"] == ".env"


def test_the_backup_uses_read_only_accounts_and_never_the_private_key():
    env = SERVICES["backup"]["environment"]
    assert env["PGUSER"] == "${AURORA_BACKUP_DB_ROLE:-aurora_backup}"
    assert Settings.model_fields["backup_db_role"].default == "aurora_backup"
    assert env["AURORA_S3_ACCESS_KEY"] == "aurora-backup"
    assert [name for name in env if "KEY" in name and "S3" not in name] == ["AURORA_BACKUP_PUBLIC_KEY"]


def test_a_deployment_without_a_backup_key_still_starts():
    """Compose reads every variable, also for services it doesn't start."""
    text = (ROOT / "docker-compose.yml").read_text()
    assert set(re.findall(r"\$\{(AURORA_BACKUP_[A-Z0-9_]+)(:?[-?])", text)) == {
        (name, ":-") for name in ("AURORA_BACKUP_PUBLIC_KEY", "AURORA_BACKUP_DB_ROLE", "AURORA_BACKUP_DB_PASSWORD",
                                  "AURORA_BACKUP_S3_SECRET_KEY", "AURORA_BACKUP_DIR", "AURORA_BACKUP_USER")}
    assert "profiles" not in SERVICES["backup"]


@pytest.mark.parametrize("service, user, secret", [
    ("api", "aurora-api", "AURORA_API_S3_SECRET_KEY"),
    ("worker-ocr", "aurora-ocr", "AURORA_OCR_S3_SECRET_KEY"),
    ("worker-inference", "aurora-inference", "AURORA_INFERENCE_S3_SECRET_KEY"),
    ("worker-maintenance", "aurora-maintenance", "AURORA_MAINTENANCE_S3_SECRET_KEY"),
])
def test_services_use_their_own_storage_user_not_the_root_key(service, user, secret):
    env = SERVICES[service]["environment"]
    assert env["AURORA_S3_ACCESS_KEY"] == user
    assert env["AURORA_S3_SECRET_KEY"].startswith("${" + secret)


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
        **{("aurora-backup", bucket): {"s3:ListBucket"} for bucket in (originals, derived, models)},
        **{("aurora-backup", f"{bucket}/*"): {"s3:GetObject"} for bucket in (originals, derived, models)},
        ("aurora-maintenance", originals): {"s3:ListBucket"},
        ("aurora-maintenance", derived): {"s3:ListBucket"},
        ("aurora-maintenance", f"{originals}/*"): {"s3:DeleteObject"},
        ("aurora-maintenance", f"{derived}/*"): {"s3:DeleteObject"},
    }


def test_every_policy_is_applied_by_the_setup_job():
    script = (ROOT / "infrastructure" / "minio" / "storage-users.sh").read_text()
    applied = set(re.findall(r"^ *apply (\S+) ", script, re.M))
    assert applied == {p.stem for p in POLICIES.glob("*.json")}

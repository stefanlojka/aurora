"""Which credentials each container gets (docker-compose.yml, infrastructure/minio/).

Every service gets the non-secret settings by name plus the credentials it uses. Only the
one-shot `init` job gets the whole .env.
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
EXPLICIT = {"service_name", "database_url", "redis_url", "s3_endpoint_url", "s3_access_key",
            "s3_secret_key", "jwt_secret", "oidc_client_secret"}
# Settings only `init` gets: the roles' passwords, and seeding (which demands the demo password).
INIT_ONLY = {"api_db_password", "ocr_db_password", "inference_db_password", "maintenance_db_password",
             "backup_db_password", "demo_password", "seed_demo_users"}
WORKERS = {"worker-ocr": "ocr", "worker-inference": "inference", "worker-maintenance": "maintenance"}
# Every credential in .env -> the services that may hold it.
HOLDERS = {
    "POSTGRES_PASSWORD": {"postgres", "init"},
    "AURORA_API_DB_PASSWORD": {"init", "api"},
    "AURORA_OCR_DB_PASSWORD": {"init", "worker-ocr"},
    "AURORA_INFERENCE_DB_PASSWORD": {"init", "worker-inference"},
    "AURORA_MAINTENANCE_DB_PASSWORD": {"init", "worker-maintenance"},
    "REDIS_PASSWORD": {"redis", "init"},
    "AURORA_API_REDIS_PASSWORD": {"redis", "init", "api"},
    "AURORA_OCR_REDIS_PASSWORD": {"redis", "init", "worker-ocr"},
    "AURORA_INFERENCE_REDIS_PASSWORD": {"redis", "init", "worker-inference"},
    "AURORA_MAINTENANCE_REDIS_PASSWORD": {"redis", "init", "worker-maintenance"},
    "AURORA_SCHEDULER_REDIS_PASSWORD": {"redis", "init", "scheduler"},
    "AURORA_REDIS_URL": {"init"},  # the host's URL; the others get their own
    "AURORA_S3_SECRET_KEY": {"minio", "storage-users", "init"},
    "AURORA_API_S3_SECRET_KEY": {"storage-users", "init", "api"},
    "AURORA_OCR_S3_SECRET_KEY": {"storage-users", "init", "worker-ocr"},
    "AURORA_INFERENCE_S3_SECRET_KEY": {"storage-users", "init", "worker-inference"},
    "AURORA_MAINTENANCE_S3_SECRET_KEY": {"storage-users", "init", "worker-maintenance"},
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
    credentials |= set(re.findall(r"^([A-Z0-9_]+_(?:PASSWORD|SECRET))=$", example, re.M))
    assert credentials == set(HOLDERS), "a new credential needs its holders listed here"
    for secret, expected in HOLDERS.items():
        holders = set()
        for name, service in SERVICES.items():
            text = json.dumps([service.get("environment") or {}, service.get("command") or []])
            if "env_file" in service or "${" + secret + "}" in text or "${" + secret + ":" in text:
                holders.add(name)
        assert holders == expected, secret


def test_only_init_gets_the_whole_env_file():
    assert {name for name, service in SERVICES.items() if "env_file" in service} == {"init"}


@pytest.mark.parametrize("service", ["api", "scheduler", *WORKERS])
def test_each_service_gets_every_non_secret_setting_by_name(service):
    env = SERVICES[service]["environment"]
    passed = {name for name, value in env.items() if value is None}
    # Read by workers/start-prefork.sh and scripts/start-api.sh, not by Settings.
    passed -= {"AURORA_OCR_CONCURRENCY", "AURORA_INFERENCE_CONCURRENCY", "AURORA_API_PROCESSES"}
    assert passed == {env_name(f) for f in Settings.model_fields} - {
        env_name(f) for f in EXPLICIT | INIT_ONLY}, (
        "a new setting must be added to x-settings, or listed as explicit or init-only here")
    assert not {env_name(f) for f in INIT_ONLY} & env.keys()


def test_only_the_api_can_sign_tokens():
    assert {s for s in SERVICES if "AURORA_JWT_SECRET" in (SERVICES[s].get("environment") or {})} == {"api"}


@pytest.mark.parametrize(("service", "name"), [("api", "api"), *WORKERS.items()])
def test_each_service_connects_as_its_own_database_role(service, name):
    url = SERVICES[service]["environment"]["AURORA_DATABASE_URL"]
    assert url.startswith(f"postgresql+psycopg://aurora_{name}:${{AURORA_{name.upper()}_DB_PASSWORD")
    assert Settings.model_fields[f"{name}_db_role"].default == f"aurora_{name}"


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


def test_the_scheduler_gets_no_database_or_storage_credentials():
    env = SERVICES["scheduler"]["environment"]
    assert not {"AURORA_DATABASE_URL", "AURORA_S3_ACCESS_KEY", "AURORA_S3_SECRET_KEY"} & env.keys()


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


@pytest.mark.parametrize(("service", "name"), [("api", "api"), ("scheduler", "scheduler"), *WORKERS.items()])
def test_each_service_connects_as_its_own_redis_user(service, name):
    url = SERVICES[service]["environment"]["AURORA_REDIS_URL"]
    assert url == f"redis://aurora-{name}:${{AURORA_{name.upper()}_REDIS_PASSWORD}}@redis:6379/0"
    assert f"--user aurora-{name} on '>${{AURORA_{name.upper()}_REDIS_PASSWORD:?" in SERVICES["redis"]["command"]


def test_compose_passes_the_whole_redis_command():
    """Compose ends a command without an error at an unquoted | > < & or ;."""
    command = SERVICES["redis"]["command"]
    assert not re.search(r"[|<>&;]", re.sub(r"'[^']*'", "", command))


@pytest.mark.parametrize(("service", "name"), WORKERS.items())
def test_a_worker_keeps_its_open_messages_where_only_its_redis_user_can_reach_them(service, name, monkeypatch):
    from app.core import queue

    own = SERVICES[service]["environment"]["AURORA_SERVICE_NAME"]
    monkeypatch.setattr(queue, "get_settings", lambda: Settings(_env_file=None, profile="test", service_name=own))
    options = queue.get_celery.__wrapped__().conf.broker_transport_options
    keys = {value for key, value in options.items() if key.startswith("unacked_")}
    assert keys == {f"{own}.unacked", f"{own}.unacked_index", f"{own}.unacked_mutex"}
    users = re.split(r"--user ", SERVICES["redis"]["command"])[1:]
    assert [user.split()[0] for user in users if f"~{own}.*" in user] == [f"aurora-{name}"]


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

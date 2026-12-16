"""Encrypted connections between the services (docker-compose.yml, docs/security/internal-tls.md).

tests/failures/test_encryption.py checks on a running stack that they are what is used.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]
CERTS = (ROOT / "infrastructure" / "certs" / "make-certs.sh").read_text()
SERVERS = {"postgres", "minio"}


def mounts(name: str) -> dict[str, str]:
    """Volume or folder -> where it is mounted."""
    return {v.rsplit(":", 2)[0] if v.endswith(":ro") else v.rsplit(":", 1)[0]: v for v in
            SERVICES[name].get("volumes", [])}


def test_each_server_gets_only_its_own_key_and_nobody_the_authoritys():
    holders = {volume: {name for name in SERVICES if volume in mounts(name)}
               for volume in COMPOSE["volumes"] if volume.startswith("certs-")}
    assert holders.pop("certs-ca") == {"certs"}
    holders.pop("certs-public")
    assert holders == {f"certs-{name}": {"certs", name} for name in SERVERS}
    for name in SERVICES:
        for volume, mount in mounts(name).items():
            assert name == "certs" or not volume.startswith("certs-") or mount.endswith(":ro"), name


def test_a_certificate_is_made_for_each_server_before_it_starts():
    assert set(re.findall(r"^server (\S+) \d+$", CERTS, re.M)) == SERVERS
    permitted = set(re.findall(r"permitted;DNS:([\w.-]+)", CERTS))
    assert permitted >= SERVERS
    for name in SERVERS:
        assert SERVICES[name]["depends_on"]["certs"] == {"condition": "service_completed_successfully"}, name


def test_every_client_of_the_database_checks_whom_it_talks_to():
    clients = {name for name, s in SERVICES.items()
               if "@postgres:" in str(s.get("environment")) or (s.get("environment") or {}).get("PGHOST")}
    assert clients == {"init", "api", "worker-ocr", "worker-inference", "worker-maintenance", "backup"}
    for name in clients:
        env = SERVICES[name]["environment"]
        assert (env["PGSSLMODE"], env["PGSSLROOTCERT"]) == ("verify-full", "/certs/ca.pem"), name
        assert "sslmode" not in env.get("AURORA_DATABASE_URL", ""), name  # would win over PGSSLMODE
        assert mounts(name)["certs-public"] == "certs-public:/certs:ro", name


def test_the_database_accepts_only_encrypted_connections_from_the_network():
    rules = [line.split() for line in (ROOT / "infrastructure/postgres/pg_hba.conf").read_text().splitlines()
             if line and not line.startswith("#")]
    assert [rule[0] for rule in rules] == ["local", "hostssl"]
    assert rules[1][-1] == "scram-sha-256"
    assert {"ssl=on", "hba_file=/etc/aurora/pg_hba.conf"} <= set(SERVICES["postgres"]["command"])


def test_every_client_of_the_storage_checks_whom_it_talks_to():
    """Boto and mc read the authority from different settings; both check the name on their own."""
    clients = {name for name, s in SERVICES.items() if "AURORA_S3_ENDPOINT_URL" in (s.get("environment") or {})}
    assert clients == {"init", "api", "worker-ocr", "worker-inference", "worker-maintenance", "backup"}
    for name in clients:
        env = SERVICES[name]["environment"]
        assert env["AURORA_S3_ENDPOINT_URL"] == "https://minio:9000", name
        assert env["AWS_CA_BUNDLE"] == "/certs/ca.pem", name
    for name in ("minio", "storage-users"):
        assert SERVICES[name]["environment"]["SSL_CERT_FILE"] == "/certs/ca.pem"
        assert mounts(name)["certs-public"] == "certs-public:/certs:ro"


def test_nothing_is_asked_for_the_storage_without_encryption():
    for path in ("docker-compose.yml", "infrastructure/minio/storage-users.sh", "scripts/restore.sh",
                 "scripts/check-storage-users.sh"):
        text = (ROOT / path).read_text()
        assert not re.search(r"http://[^\s\"]*(minio|localhost):9000", text), path

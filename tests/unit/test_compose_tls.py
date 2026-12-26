"""Encrypted connections between the services (docker-compose.yml, docs/security.md).

tests/failures/test_encryption.py checks on a running stack that they are what is used.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]
CERTS = (ROOT / "infrastructure" / "certs" / "make-certs.sh").read_text()
SERVERS = {"postgres", "minio", "api", "web"}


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
    assert clients == {"init", "api", "worker-ocr", "worker-inference", "worker-maintenance",
                       "worker-suggestions", "backup"}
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


def test_the_api_speaks_only_https_and_has_no_port_on_this_computer():
    assert "ports" not in SERVICES["api"]
    start = (ROOT / "scripts" / "start-api.sh").read_text()
    assert "--ssl-certfile /tls/public.crt --ssl-keyfile /tls/private.key" in start
    for path in ("docker-compose.yml", "infrastructure/docker/nginx/app.conf"):
        assert "http://api:" not in (ROOT / path).read_text()
    assert "https://localhost:8000/health/ready" in str(SERVICES["api"]["healthcheck"]["test"])


def test_the_end_of_every_certificate_is_watched():
    addresses = SERVICES["api"]["environment"]["AURORA_CERTIFICATE_ADDRESSES"].split(",")
    assert addresses.pop(0) == "file:///certs/ca.pem"
    assert {re.match(r"\w+://(\w+):\d+$", address)[1] for address in addresses} == SERVERS


def test_the_web_server_and_prometheus_check_that_it_is_the_real_api():
    nginx = (ROOT / "infrastructure/docker/nginx/app.conf").read_text()
    for line in ("proxy_ssl_verify on;", "proxy_ssl_trusted_certificate /certs/ca.pem;", "proxy_ssl_name api;"):
        assert line in nginx
    jobs = {job["job_name"]: job for job in yaml.safe_load(
        (ROOT / "infrastructure/monitoring/prometheus/prometheus.yml").read_text())["scrape_configs"]}
    assert (jobs["aurora-api"]["scheme"], jobs["aurora-api"]["tls_config"]) == ("https", {"ca_file": "/certs/ca.pem"})
    for name in ("web", "prometheus"):
        assert mounts(name)["certs-public"].startswith("certs-public:/certs:ro")


def test_http_redirect_uses_configured_public_host_not_request_host():
    script = (ROOT / "infrastructure/docker/nginx/40-aurora-tls.sh").read_text()
    assert "return 308 https://$public_host$shown\\$request_uri;" in script
    assert "return 308 https://\\$host" not in script
    assert "return 421" in script
    assert SERVICES["web"]["environment"]["AURORA_PUBLIC_HOST"] == "${AURORA_PUBLIC_HOST:-localhost}"


def test_restore_stops_every_service_that_writes_to_the_database():
    """Also the optional worker, where it runs: nothing may write while the database is swapped."""
    script = (ROOT / "scripts/restore.sh").read_text()
    always = re.search(r'^APP_SERVICES="([^"]+)"$', script, re.M)[1].split()
    writers = {name for name, s in SERVICES.items()
               if "AURORA_DATABASE_URL" in (s.get("environment") or {}) and s.get("restart") != "no"}
    assert writers - set(always) == {"worker-suggestions"}
    assert {name for name in writers if SERVICES[name].get("profiles")} == {"worker-suggestions"}
    assert 'if [ -n "$(docker compose ps -q worker-suggestions 2>/dev/null)" ]; then' in script
    assert "OPTIONAL_WORKER=worker-suggestions" in script
    assert "docker compose stop $APP_SERVICES $OPTIONAL_WORKER backup" in script


@pytest.mark.parametrize("failing", ["", "backup", "worker-suggestions"])
@pytest.mark.parametrize("optional", ["", "worker-suggestions"])
def test_after_a_restore_neither_backups_nor_the_optional_worker_stop_the_rest(tmp_path, optional, failing):
    """The script's own function, with a stand-in for docker."""
    script = (ROOT / "scripts/restore.sh").read_text()
    function = re.search(r"^restart\(\) \{\n.*?^\}\n", script, re.M | re.S)[0]
    log = tmp_path / "log"
    simulated = f"""set -euo pipefail
        docker() {{ echo "${{@: -1}}" >> "{log}"; [ "${{@: -1}}" != "{failing or 'none'}" ]; }}
        APP_SERVICES="api web"; OPTIONAL_WORKER="{optional}"
        {function}
        trap restart EXIT"""
    run = subprocess.run(["bash", "-c", simulated],  # noqa: S603, S607
                         capture_output=True, text=True, check=False)
    assert run.returncode == 0
    assert log.read_text().split() == ["web", "backup", *([optional] if optional else [])]
    assert ("didn't start" in run.stderr) == (failing != "" and failing in {"backup", optional})


def test_restore_does_not_pipe_sql_through_psql_or_untar_unvalidated_on_host():
    script = (ROOT / "scripts/restore.sh").read_text()
    assert "workers.backup.extract" in script
    assert "| tar -x" not in script
    assert "pg_restore --no-owner --no-privileges --exit-on-error --single-transaction" in script
    assert "pg_restore --no-owner --no-privileges --file -" not in script

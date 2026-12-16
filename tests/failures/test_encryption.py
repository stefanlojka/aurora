"""The services' connections are encrypted, and the servers refuse any other
(docs/security/internal-tls.md)."""

from __future__ import annotations

import json
import re
import time

import httpx
import pytest

from tests.failures.stack import API, WEB, api_metrics, compose, small_document, wait_until

CONNECT = """
import os, psycopg
url = os.environ["AURORA_DATABASE_URL"].replace("+psycopg", "")
with psycopg.connect(url, connect_timeout=5) as c:
    print(*c.execute("select ssl, version from pg_stat_ssl where pid = pg_backend_pid()").fetchone())
"""
STORE = """
from app.core.storage import get_storage
get_storage()._client.list_objects_v2(Bucket="aurora-originals", MaxKeys=1)
print("answered")
"""
OTHER_CA = "/etc/ssl/certs/ca-certificates.crt"


def run(program: str, service: str, *changed: str) -> str:
    settings = [part for setting in changed for part in ("-e", setting)]
    return compose("exec", "-T", *settings, service, "python", "-c", program).strip().splitlines()[-1]


def connect(service: str, *changed: str) -> str:
    return run(CONNECT, service, *changed)


def certificates(command: str) -> str:
    return compose("run", "--rm", "--no-deps", "-T", "--entrypoint", "sh", "certs", "-c", command)


def test_every_database_connection_is_encrypted(stack):
    stack.finish(stack.upload(small_document()), 60)
    rows = compose("exec", "-T", "postgres", "psql", "-U", "aurora", "-d", "aurora", "-At", "-c", """
        select a.usename, s.ssl, s.version from pg_stat_activity a join pg_stat_ssl s using (pid)
        where a.client_addr is not null""").split()
    assert {row.split("|")[0] for row in rows} >= {
        "aurora_api", "aurora_ocr", "aurora_inference", "aurora_maintenance"}
    assert {row.split("|", 1)[1] for row in rows} == {"t|TLSv1.3"}


@pytest.mark.parametrize("service", ["api", "worker-ocr"])
def test_the_database_refuses_and_is_refused(stack, service):
    assert connect(service) == "True TLSv1.3"
    with pytest.raises(AssertionError, match=r"no pg_hba\.conf entry"):
        connect(service, "PGSSLMODE=disable")
    with pytest.raises(AssertionError, match="certificate verify failed"):
        connect(service, f"PGSSLROOTCERT={OTHER_CA}")


def test_the_storage_refuses_and_is_refused(stack):
    assert run(STORE, "api") == "answered"
    for changed in ("AURORA_S3_ENDPOINT_URL=http://minio:9000", f"AWS_CA_BUNDLE={OTHER_CA}"):
        with pytest.raises(AssertionError):
            run(STORE, "api", changed)


def test_the_api_answers_only_over_https(stack):
    assert "aurora_dependency_up" in api_metrics()  # checks the certificate and the name
    with pytest.raises(AssertionError, match=r"RemoteDisconnected|ConnectionReset|BadStatusLine"):
        run("import urllib.request; urllib.request.urlopen('http://api:8000/health/live')", "api")
    with pytest.raises(httpx.ConnectError):
        httpx.get("http://localhost:18000/health/live")  # no port on this computer
    unencrypted = API.replace("https", "http").replace("18443", "18080")
    r = httpx.post(f"{unencrypted}/auth/token", json={"email": "a@b.example", "password": "x"})
    assert (r.status_code, r.text) == (403, "The API answers only over HTTPS.\n")
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        httpx.get(WEB)  # an authority that only those who were told about it know


def test_prometheus_reads_the_api_over_https(stack):
    targets = json.loads(compose("exec", "-T", "prometheus", "wget", "-qO-",
                                 "http://localhost:9090/api/v1/targets?state=active"))["data"]["activeTargets"]
    [api] = [t for t in targets if t["labels"]["job"] == "aurora-api"]
    assert (api["scrapeUrl"], api["health"]) == ("https://api:8000/metrics", "up"), api["lastError"]


def test_the_end_of_each_certificate_is_known(stack):
    def read():
        ends = dict(re.findall(
            r'aurora_certificate_expiry_timestamp_seconds{server="(\w+)"} (\S+)', api_metrics()))
        return ends if ends.keys() == {"ca", "postgres", "minio", "api", "web"} else None

    ends = wait_until(read, 90, "the ends of all five")  # the API starts before the web server
    days = {server: (float(end) - time.time()) / 86400 for server, end in ends.items()}
    assert days.pop("ca") > 3600
    assert all(364 < left <= 730 for left in days.values()), days


def test_starting_again_changes_no_certificate(stack):
    read = "sha256sum /ca/* /public/* /servers/*/*"
    before = certificates(read)
    assert compose("run", "--rm", "--no-deps", "-T", "certs").split("\n")[0] == "certs: ready"
    assert certificates(read) == before


def test_a_certificate_about_to_expire_is_renewed_and_the_clients_accept_it(stack):
    certificates("""cd /tmp; echo "subjectAltName=DNS:postgres" > extensions
        openssl req -new -key /servers/postgres/private.key -subj /CN=postgres -out request
        openssl x509 -req -in request -CA /ca/ca.pem -CAkey /ca/ca.key -days 300 -extfile extensions \\
            -out /servers/postgres/public.crt""")
    assert "new certificate for postgres" in compose("run", "--rm", "--no-deps", "-T", "certs")
    compose("restart", "postgres")
    compose("up", "--detach", "--no-deps", "--wait", "postgres")
    assert connect("api") == "True TLSv1.3"
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"


def test_the_authority_is_good_for_no_other_name(stack):
    """Somebody who was told to trust it isn't at risk from a certificate for another website."""
    with pytest.raises(AssertionError, match="permitted subtree violation"):
        certificates("""cd /tmp; echo "subjectAltName=DNS:bank.example" > extensions
            openssl req -new -key /servers/postgres/private.key -subj /CN=bank.example -out request
            openssl x509 -req -in request -CA /ca/ca.pem -CAkey /ca/ca.key -days 9 -extfile extensions -out made
            openssl verify -CAfile /ca/ca.pem made""")

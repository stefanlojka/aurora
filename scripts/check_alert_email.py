#!/usr/bin/env python3
"""Check that an alert in Prometheus ends up as an email, and its end as another one.

Starts Prometheus and Grafana as docker-compose.yml does, in a project of their own without
published ports, with a small mail server that also plays the five services Prometheus watches.
One of them is "down" first. The configuration is a copy of infrastructure/monitoring in which
only the waiting times are shorter. The mail server demands encryption and a login; nothing is
sent anywhere else.

Usage: python3 scripts/check_alert_email.py   (needs Docker and openssl; about 1 minute)
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Inside the repository (git-ignored): Docker hosts in a VM may not see the system temp dir.
WORK = ROOT / "artifacts" / "check-alert-email"
TO, USER, PASSWORD = "oncall@aurora.test", "aurora-mailer", "only-for-this-check"

SHORTER = {
    "prometheus/prometheus.yml": {r"scrape_interval: \w+": "scrape_interval: 1s",
                                  r"evaluation_interval: \w+": "evaluation_interval: 1s"},
    "prometheus/alerts.yml": {r"for: \w+": "for: 0s"},
    "grafana/provisioning/alerting/aurora.yml": {
        r"    interval: \w+": "    interval: 10s", r"group_wait: \w+": "group_wait: 1s",
        r"group_interval: \w+": "group_interval: 5s"},
}

OVERRIDE = """
services:
  certs:
    entrypoint: ["true"]
  prometheus:
    ports: !reset []
    volumes:
      - "{work}/monitoring/prometheus:/etc/prometheus:ro"
      - "{work}/trusted:/certs:ro"  # in place of the volume from `certs`
    depends_on: [mail]
  grafana:
    ports: !reset []
    environment:
      SSL_CERT_FILE: /check/cert.pem  # trust the mail server's certificate
    volumes:
      - "{work}/monitoring/grafana/provisioning:/etc/grafana/provisioning:ro"
      - "{work}/cert.pem:/check/cert.pem:ro"
  mail:
    image: python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
    command: ["python", "-u", "/check/server.py"]
    volumes: ["{work}:/check:ro"]
    networks:
      monitoring:
        aliases: [mail.aurora.test, api, worker-ocr, worker-inference, worker-maintenance, backup]
"""

# Prints one JSON line per email. Port 9103 (the maintenance worker) answers once /tmp/up exists.
SERVER = r'''
import base64, email, email.policy, http.server, json, os, socketserver, ssl, threading
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("/check/cert.pem", "/check/key.pem")

class Metrics(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        up = self.server.server_port != 9103 or os.path.exists("/tmp/up")
        self.send_response(200 if up else 503)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
    def log_message(self, *args):
        pass

class Mail(socketserver.StreamRequestHandler):
    def say(self, line):
        self.wfile.write(line.encode() + b"\r\n")
    def handle(self):
        encrypted, login, to = False, None, []
        self.say("220 mail.aurora.test")
        while line := self.rfile.readline().decode().strip():
            verb = line.split()[0].upper()
            if verb == "EHLO":
                self.say("250-mail.aurora.test")
                self.say("250 AUTH PLAIN" if encrypted else "250 STARTTLS")
            elif verb == "STARTTLS":
                self.say("220 go ahead")
                self.request = context.wrap_socket(self.request, server_side=True)
                self.setup()
                encrypted = True
            elif verb == "AUTH":
                login = base64.b64decode(line.split()[2]).decode().split("\0")[1:]
                self.say("235 ok")
            elif verb == "RCPT":
                to.append(line.split(":", 1)[1].split(">")[0].strip("< "))
                self.say("250 ok")
            elif verb == "DATA":
                self.say("354 go ahead")
                raw = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    raw += part
                message = email.message_from_bytes(raw, policy=email.policy.default)
                text = message.get_body(("plain", "html")).get_content()
                print(json.dumps({"encrypted": encrypted, "login": login, "to": to, "text": text,
                                  "subject": message["subject"], "from": message["from"]}))
                self.say("250 ok")
            elif verb == "QUIT":
                return self.say("221 bye")
            else:
                self.say("250 ok")

for port in (8000, 9101, 9102, 9103, 9104):
    server = http.server.ThreadingHTTPServer(("", port), Metrics)
    if port == 8000:  # the API
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever).start()
socketserver.ThreadingTCPServer(("", 2525), Mail).serve_forever()
'''


def compose(*args: str, check: bool = True) -> str:
    """With the example settings instead of the developer's .env."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME") or k.startswith("DOCKER_")}
    env |= {"ALERT_EMAIL_TO": TO, "ALERT_EMAIL_FROM": "alerts@aurora.test", "ALERT_SMTP_USER": USER,
            "ALERT_SMTP_PASSWORD": PASSWORD, "ALERT_SMTP_HOST": "mail.aurora.test:2525"}
    done = subprocess.run(  # noqa: S603
        ["docker", "compose", "--project-name", "aurora-check-alerts",  # noqa: S607
         "--env-file", str(ROOT / ".env.example"), "--file", str(ROOT / "docker-compose.yml"),
         "--file", str(WORK / "override.yml"), *args],
        capture_output=True, text=True, env=env, check=False)
    if check and done.returncode:
        sys.exit(f"docker compose {args[0]} failed: {done.stderr[-1500:]}")
    return done.stdout


def prepare() -> None:
    shutil.rmtree(WORK, ignore_errors=True)
    shutil.copytree(ROOT / "infrastructure" / "monitoring", WORK / "monitoring")
    for name, changes in SHORTER.items():
        path = WORK / "monitoring" / name
        text = path.read_text()
        for pattern, replacement in changes.items():
            text, count = re.subn(pattern, replacement, text)
            assert count, f"{pattern} isn't in {name} any more"
        path.write_text(text)
    (WORK / "override.yml").write_text(OVERRIDE.format(work=WORK))
    (WORK / "server.py").write_text(SERVER)
    subprocess.run(  # noqa: S603
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",  # noqa: S607
         "-nodes", "-days", "1", "-subj", "/CN=mail.aurora.test", "-addext",
         "subjectAltName=DNS:mail.aurora.test,DNS:api", "-keyout", str(WORK / "key.pem"),
         "-out", str(WORK / "cert.pem")], check=True, capture_output=True)
    (WORK / "trusted").mkdir()
    shutil.copy(WORK / "cert.pem", WORK / "trusted" / "ca.pem")
    (WORK / "key.pem").chmod(0o644)  # read by another user in the container; made for this check


def expect(subject: str, text: str) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        mails = [json.loads(line) for line in compose("logs", "--no-log-prefix", "mail").splitlines()
                 if line.startswith("{")]
        for mail in mails:
            if mail["subject"] == subject and text in html.unescape(mail["text"]):
                assert mail["encrypted"] and mail["login"] == [USER, PASSWORD], "not encrypted, or no login"
                assert mail["to"] == [TO] and "alerts@aurora.test" in mail["from"]
                print(f"ok    {subject}: {text}")
                return
        time.sleep(2)
    print(compose("logs", "--tail", "40", "grafana"))
    for mail in mails:
        print(f"received: {mail['subject']}")
    sys.exit(f"FAIL  no email {subject!r} with {text!r}")


def main() -> None:
    prepare()
    try:
        compose("up", "--detach", "mail", "prometheus", "grafana")
        expect("[AURORA] Problem: AuroraTargetDown",
               "PROBLEM (critical): aurora-worker-maintenance is not reachable")
        compose("exec", "-T", "mail", "touch", "/tmp/up")  # noqa: S108 - inside the container
        expect("[AURORA] Solved: AuroraTargetDown", "SOLVED: aurora-worker-maintenance is not reachable")
        compose("stop", "prometheus")
        expect("[AURORA] Problem: DatasourceError", "Grafana can't read the alerts from Prometheus")
    finally:
        compose("down", "--volumes", "--remove-orphans", check=False)
        shutil.rmtree(WORK, ignore_errors=True)
    print("alert emails work")


if __name__ == "__main__":
    main()

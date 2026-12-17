"""scripts/watch-host.sh, with stand-ins for what it checks and a real (local) mail server."""

import base64
import email
import email.policy
import os
import shutil
import socketserver
import ssl
import subprocess
import threading
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "watch-host.sh"
PASSWORD = 'only "for" this\\test # really'
SETTINGS = f"""\
ALERT_EMAIL_TO=oncall@aurora.test; second@aurora.test       # several: separate them with ;
ALERT_EMAIL_FROM="alerts@aurora.test"
ALERT_SMTP_USER=aurora-mailer
ALERT_SMTP_PASSWORD='{PASSWORD}'   # not the password of your mail account
"""
# Each fails while a file with its name exists. Everything else about curl is the real one.
DOCKER = """#!/bin/bash
[ ! -e "$STAND_INS/docker-hangs" ] || exec sleep 60
[ ! -e "$STAND_INS/docker" ]
"""
CURL = """#!/bin/bash
printf '%s\\n' "$*" >> "$STAND_INS/command-lines"
case "$*" in
    *127.0.0.1:8443/) [ ! -e "$STAND_INS/web" ] ;;
    *127.0.0.1:9090/-/ready) [ ! -e "$STAND_INS/prometheus" ] ;;
    *127.0.0.1:3000/api/health) [ ! -e "$STAND_INS/grafana" ] ;;
    *) exec {curl} "$@" ;;
esac
"""


class Mail(socketserver.StreamRequestHandler):
    """Takes mail only after STARTTLS and a login."""

    def say(self, line):
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self):
        encrypted, login, to = False, None, []
        self.say("220 mail")
        while line := self.rfile.readline().decode().strip():
            verb = line.split()[0].upper()
            if verb == "EHLO":
                self.say("250-mail")
                self.say("250 AUTH PLAIN" if encrypted else "250 STARTTLS" if self.server.tls else "250 HELP")
            elif verb == "STARTTLS":
                self.say("220 go ahead")
                self.request = self.server.context.wrap_socket(self.request, server_side=True)
                self.setup()
                encrypted = True
            elif verb == "AUTH":
                self.say("334 ")
                login = base64.b64decode(self.rfile.readline()).decode().split("\0")[1:]
                self.say("235 ok")
            elif verb == "RCPT":
                to.append(line.split("<")[1].split(">")[0])
                self.say("250 ok")
            elif verb == "DATA":
                self.say("354 go ahead")
                raw = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    raw += part
                message = email.message_from_bytes(raw, policy=email.policy.default)
                self.server.mails.append({"login": login, "to": to, "header": message["to"],
                                          "subject": message["subject"], "from": message["from"],
                                          "date": message["date"].datetime, "text": message.get_content().replace("\r\n", "\n")})
                self.say("250 ok")
            elif verb == "QUIT":
                self.say("221 bye")
                return
            else:
                self.say("250 ok")


class Host:
    def __init__(self, folder: Path, server, curl: str):
        self.folder, self.server = folder, server
        (folder / "scripts").mkdir()
        shutil.copy(SCRIPT, folder / "scripts")
        self.stand_ins = folder / "bin"
        self.stand_ins.mkdir()
        for name, text in (("docker", DOCKER), ("curl", CURL.format(curl=curl))):
            (self.stand_ins / f"{name}").write_text(text)
            (self.stand_ins / f"{name}").chmod(0o755)
        self.marks = folder / "marks"
        self.marks.mkdir()
        self.configure(SETTINGS)

    def configure(self, settings: str) -> None:
        port = self.server.server_address[1]
        (self.folder / ".env").write_text(f"{settings}ALERT_SMTP_HOST=localhost:{port}\n")

    def stop(self, *names):
        for name in names:
            (self.marks / name).touch()

    def start(self, *names):
        for name in names:
            (self.marks / name).unlink()

    def watch(self, times=1) -> str:
        for _ in range(times):
            done = subprocess.run(  # noqa: S603
                ["/bin/bash", str(self.folder / "scripts" / "watch-host.sh")], cwd="/", text=True,
                env={"PATH": f"{self.stand_ins}:/usr/bin:/bin", "STAND_INS": str(self.marks),
                     "CURL_CA_BUNDLE": str(self.server.certificate), "HOME": str(self.folder)},
                capture_output=True, check=False, timeout=100)
            assert (done.returncode, done.stderr) == (0, "")
        return done.stdout

    @property
    def subjects(self):
        return [mail["subject"].removeprefix("[AURORA] ").split(":")[0] for mail in self.server.mails]


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    folder = tmp_path_factory.mktemp("certificate")
    subprocess.run(  # noqa: S603
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",  # noqa: S607
         "-days", "1", "-subj", "/CN=localhost",
         "-addext", "subjectAltName=DNS:localhost", "-keyout", str(folder / "key.pem"),
         "-out", str(folder / "cert.pem")], check=True, capture_output=True)
    return folder


@pytest.fixture
def host(tmp_path, certificate):
    curl = "/usr/bin/curl" if os.path.exists("/usr/bin/curl") else shutil.which("curl")
    if not curl:
        pytest.skip("needs curl")
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Mail) as server:
        server.daemon_threads = True
        server.tls, server.mails, server.certificate = True, [], certificate / "cert.pem"
        server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.context.load_cert_chain(certificate / "cert.pem", certificate / "key.pem")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield Host(tmp_path, server, curl)
        server.shutdown()


def test_no_email_while_everything_works(host):
    assert host.watch(3).split(" ", 1)[1] == "Docker=ok Web=ok Prometheus=ok Grafana=ok\n"
    assert host.server.mails == []


def test_a_single_failure_is_not_reported(host):
    host.stop("grafana")
    assert "Grafana=failed(1)" in host.watch()
    host.start("grafana")
    host.watch(2)
    assert host.server.mails == []


@pytest.mark.parametrize("name", ["docker", "web", "prometheus", "grafana"])
def test_a_long_failure_gives_one_email_and_its_end_another(host, name):
    host.stop(name)
    host.watch(5)
    assert host.subjects == ["Problem"]
    assert host.server.mails[0]["text"].startswith(f"- {name.capitalize()} doesn't answer\n\n")
    host.start(name)
    host.watch(3)
    assert host.subjects == ["Problem", "Solved"]


def test_docker_taking_everything_down_gives_one_email(host):
    host.stop("docker", "web", "prometheus", "grafana")
    host.watch(4)
    assert host.subjects == ["Problem"]
    assert host.server.mails[0]["text"].count("doesn't answer\n") == 4


def test_another_failure_is_reported_and_the_all_clear_waits_for_both(host):
    host.stop("grafana")
    host.watch(3)
    host.stop("prometheus")
    host.watch(3)
    assert host.subjects == ["Problem", "Problem"]
    host.start("grafana")
    host.watch(2)
    assert len(host.subjects) == 2
    host.start("prometheus")
    host.watch(2)
    assert host.subjects == ["Problem", "Problem", "Solved"]


def test_the_email_is_encrypted_addressed_and_after_a_login(host):
    host.stop("grafana")
    host.watch(2)
    [mail] = host.server.mails
    assert mail["login"] == ["aurora-mailer", PASSWORD]
    assert mail["to"] == ["oncall@aurora.test", "second@aurora.test"]
    assert mail["header"] == "oncall@aurora.test, second@aurora.test"
    assert mail["from"] == "AURORA <alerts@aurora.test>"
    assert mail["date"].tzinfo


def test_the_password_is_on_no_command_line_and_in_no_file(host):
    host.stop("grafana")
    host.watch(2)
    assert len(host.server.mails) == 1
    written = [host.marks / "command-lines", *(host.folder / "artifacts").rglob("*")]
    assert len(written) > 3
    for path in written:
        assert path.is_dir() or 'only "for"' not in path.read_text(), path


def test_nothing_is_sent_to_a_server_without_encryption(host):
    host.server.tls = False
    host.stop("grafana")
    assert "NOT SENT, will try again: curl: (" in host.watch(2)
    assert host.server.mails == []


def test_an_email_that_could_not_be_sent_is_tried_again(host):
    host.server.tls = False
    host.stop("grafana")
    host.watch(3)
    host.server.tls = True
    host.watch(2)
    assert host.subjects == ["Problem"]
    host.server.tls = False
    host.start("grafana")
    host.watch(2)
    host.server.tls = True
    host.watch(2)
    assert host.subjects == ["Problem", "Solved"]


def test_without_an_address_it_only_logs(host):
    host.configure("ALERT_EMAIL_TO=\n")
    host.stop("grafana")
    assert "Grafana=failed(2) | no email: ALERT_EMAIL_TO" in host.watch(2)
    assert host.server.mails == []
    host.configure(SETTINGS)  # set during the outage: reported then
    host.watch()
    assert host.subjects == ["Problem"]


def test_docker_not_answering_at_all_counts_as_a_failure(host):
    script = host.folder / "scripts" / "watch-host.sh"
    script.write_text(script.read_text().replace("LIMIT=10 ", "LIMIT=1 "))
    host.stop("docker-hangs")
    assert "Docker=failed(1) Web=ok Prometheus=ok" in host.watch()


def test_the_log_is_kept_short_and_a_damaged_state_does_not_stop_the_watch(host):
    host.watch()
    log = host.folder / "artifacts" / "host-watch" / "watch.log"
    log.write_text("old\n" * 3000)
    (log.parent / "state").write_text("Docker x\n\0\nGrafana\n")
    host.watch()
    assert len(log.read_text().splitlines()) == 2016
    assert (log.parent / "state").read_text() == "Docker 0 no\nWeb 0 no\nPrometheus 0 no\nGrafana 0 no\n"

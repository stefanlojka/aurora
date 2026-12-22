"""The disposable stack the failure tests break (scripts/check-stack.sh), and what they check on it.

Everything goes through that script or its fixed ports, so no other stack can be reached.
"""

from __future__ import annotations

import io
import json
import ssl
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check-stack.sh"
DIR = ROOT / "artifacts" / "check-stack"
ENV_FILE = DIR / ".env"
LOGS = ROOT / "artifacts" / "failure-logs"
WEB = "https://localhost:18443"
API = f"{WEB}/api/v1"
CA = DIR / "artifacts" / "internal-ca.pem"  # the stack's copy of scripts/ca-certificate.sh writes it
DEPENDENCY = {"postgres": "database", "minio": "storage"}
FINAL = ("IN_REVIEW", "FAILED", "APPROVED")

# Runs in the worker container. The busy child process (workers/runner.py) is the parent of Tesseract.
SIGNAL_BUSY_CHILD = """
import os, signal, sys
for pid in filter(str.isdigit, os.listdir("/proc")):
    try:
        if open(f"/proc/{pid}/comm").read().strip() == "tesseract":
            parent = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
            os.kill(parent, signal.Signals[sys.argv[1]])
            print(parent)
            break
    except OSError:
        continue  # it ended meanwhile
"""


def check_stack(command: str, *args: str, stdin: str = "", timeout: float = 300) -> str:
    done = subprocess.run([str(SCRIPT), command, *args], capture_output=True, text=True,  # noqa: S603
                          input=stdin, timeout=timeout, check=False)
    assert done.returncode == 0, f"{command} {' '.join(args[:3])}: {done.stderr[-500:]}"
    return done.stdout


def compose(*args: str, stdin: str = "", timeout: float = 300) -> str:
    return check_stack("compose", *args, stdin=stdin, timeout=timeout)


def run_script(name: str, *args: str, stdin: str = "") -> str:
    """Run the stack's own copy of a script; it finds relative paths inside that copy."""
    return check_stack("script", name, *args, stdin=stdin)


def api_metrics() -> str:
    """From inside, like Prometheus: the API has no port on this computer."""
    return compose("exec", "-T", "api", "python", "-c", """
import ssl, urllib.request
context = ssl.create_default_context(cafile="/certs/ca.pem")
print(urllib.request.urlopen("https://api:8000/metrics", timeout=10, context=context).read().decode())""")


def save_logs(name: str) -> None:
    """Keep what explains a failure. Later tests recreate containers, and their logs go with them."""
    LOGS.mkdir(parents=True, exist_ok=True)
    parts = {
        "containers": ("ps", "--all"),
        "unfinished stages": ("exec", "-T", "postgres", "psql", "-U", "aurora", "-d", "aurora", "-c", """
            select r.document_id, s.run_id, s.stage, s.status, s.attempts, s.available_at, s.locked_until,
                s.updated_at, now()
            from stage_executions s join processing_runs r on r.id = s.run_id
            where r.status in ('queued', 'running') order by s.updated_at"""),
        "maintenance timetable": ("exec", "-T", "postgres", "psql", "-U", "aurora", "-d", "aurora", "-c",
                                  "select * from scheduled_jobs order by name"),
        "logs": ("logs", "--timestamps"),
    }
    with (LOGS / f"{name}.log").open("w") as out:
        for title, command in parts.items():
            try:
                text = compose(*command)
            except (AssertionError, subprocess.TimeoutExpired) as exc:  # the service may be the one that is down
                text = f"not available: {exc}"
            out.write(f"== {title}\n{text}\n")


def wait_until(condition: Callable[[], object], seconds: float, what: str):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.3)
    raise AssertionError(f"not within {seconds:.0f} s: {what}")


def query(sql: str, document_id: str) -> list[list[str]]:
    """Rows of a read-only query about one document, written as :'document' in the query.

    Only for checks: the tests change nothing in the database.
    """
    out = compose("exec", "-T", "-e", "PGOPTIONS=-c default_transaction_read_only=on", "postgres",
                  "psql", "-U", "aurora", "-d", "aurora", "-At", "-F", "\t", "-v", "ON_ERROR_STOP=1",
                  "-v", f"document={document_id}", stdin=sql)
    return [line.split("\t") for line in out.splitlines()]


def scan(pages: int) -> bytes:
    """A scanned PDF that keeps the OCR busy for about a second per page. Each one is unique."""
    page = Image.open(ROOT / "samples" / "application-scan.png").convert("L")
    out = io.BytesIO()
    page.save(out, "PDF", save_all=True, append_images=[page] * (pages - 1), resolution=200)
    return out.getvalue() + f"\n%{uuid.uuid4()}".encode()


def scan_with_text() -> bytes:
    """A scanned invoice with the invisible text that scanning software adds."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(595, 842))
    c.drawImage(ImageReader(Image.new("L", (595, 842), 255)), 0, 0, 595, 842)
    text = c.beginText(60, 760)
    text.setTextRenderMode(3)
    for line in ("INVOICE", "Invoice number: INV-2026-0417", "Invoice date: 2026-03-14",
                 "Total amount: 1200.00 EUR"):
        text.textLine(line)
    c.drawText(text)
    c.save()
    return out.getvalue() + f"\n%{uuid.uuid4()}".encode()


def small_document() -> bytes:
    return (ROOT / "samples" / "invoice-digital.pdf").read_bytes() + f"\n%{uuid.uuid4()}".encode()


@dataclass
class Stage:
    status: str
    attempts: int


class Stack:
    def __init__(self) -> None:
        lines = ENV_FILE.read_text().splitlines()
        self.learn_authority()
        self._password = next(x.split("=", 1)[1] for x in lines if x.startswith("AURORA_DEMO_PASSWORD="))

    def learn_authority(self) -> None:
        """Again whenever the volumes were deleted: the stack then has a new one."""
        run_script("ca-certificate.sh")
        self.tls = ssl.create_default_context(cafile=CA)

    def client(self, user: str = "reviewer") -> httpx.Client:
        r = httpx.post(f"{API}/auth/token", timeout=30, verify=self.tls,
                       json={"email": f"{user}@aurora.example", "password": self._password})
        assert r.status_code == 200, f"sign-in as {user}: {r.status_code}"
        return httpx.Client(base_url=API, timeout=30, verify=self.tls,
                            headers={"Authorization": f"Bearer {r.json()['access_token']}"})

    # -- documents -----------------------------------------------------------
    def try_upload(self, client: httpx.Client, data: bytes) -> httpx.Response:
        return client.post("/documents", data={"access_group": "finance"},
                           files={"file": ("failure-test.pdf", data, "application/pdf")})

    def upload(self, data: bytes) -> str:
        with self.client() as c:
            r = self.try_upload(c, data)
        assert r.status_code == 202, r.text
        return r.json()["document"]["id"]

    def document(self, document_id: str) -> dict:
        with self.client() as c:
            r = c.get(f"/documents/{document_id}")
        assert r.status_code == 200, r.text
        return r.json()["document"]

    def reprocess(self, document_id: str) -> None:
        with self.client("admin") as c:
            r = c.post(f"/documents/{document_id}/reprocess")
        assert r.status_code == 202, r.text

    def finish(self, document_id: str, seconds: float) -> dict:
        """The document once its processing has ended, whatever the outcome."""
        def ended():
            document = self.document(document_id)
            return document if document["status"] in FINAL else None

        return wait_until(ended, seconds, f"document {document_id} processed")

    def ocr(self, document_id: str) -> Stage:
        """The OCR stage of the document's newest run."""
        [[status, attempts]] = query("""
            select s.status, s.attempts
            from stage_executions s join processing_runs r on r.id = s.run_id
            where s.stage = 'ocr' and r.document_id = :'document'
            order by r.run_number desc limit 1""", document_id)
        return Stage(status, int(attempts))

    def in_ocr(self, pages: int = 12) -> str:
        """A document whose OCR has just started, with about a second of work per page ahead."""
        document_id = self.upload(scan(pages))

        def reading():
            document = self.document(document_id)
            assert document["status"] != "FAILED", document["failure_reason"]
            return document["status"] == "OCR_RUNNING"

        wait_until(reading, 30, "OCR started")
        return document_id

    # -- faults --------------------------------------------------------------
    def signal_busy_child(self, name: str) -> str:
        """Send a signal to the worker process that is reading a page; returns its pid.

        Between two pages no process is busy for a moment, so this tries again.
        """
        return wait_until(
            lambda: compose("exec", "-T", "worker-ocr", "python", "-c", SIGNAL_BUSY_CHILD, name).strip(),
            8, f"a busy OCR process to send {name}")

    def assert_hit(self, document_id: str) -> None:
        """The fault interrupted the first attempt. Otherwise the test would prove nothing."""
        assert self.ocr(document_id) == Stage("running", 1), "the fault came too late"

    @contextmanager
    def outage(self, service: str, seconds: float = 30) -> Iterator[None]:
        """Kill a service for this long, then start it and wait until it is healthy."""
        compose("kill", service)
        killed = time.monotonic()
        try:
            yield
            # Prometheus waits 10 s for an answer. It needs this one for the alert.
            assert f'aurora_dependency_up{{dependency="{DEPENDENCY[service]}"}} 0.0' in api_metrics()
            time.sleep(max(0.0, seconds - (time.monotonic() - killed)))
        finally:
            compose("up", "--detach", "--no-deps", "--wait", service)

    def ocr_time_limit(self, seconds: int, **settings: str):
        return self.ocr_settings(AURORA_OCR_TASK_TIMEOUT_SECONDS=str(seconds), **settings)

    def ocr_setting(self, name: str, value: str):
        return self.ocr_settings(**{name: value})

    @contextmanager
    def ocr_settings(self, **changed: str) -> Iterator[None]:
        """The OCR worker restarted with these settings changed, and restarted as it was afterwards."""
        restart = ("up", "--detach", "--no-deps", "--wait", "worker-ocr")
        settings = ENV_FILE.read_text()
        try:
            ENV_FILE.write_text(settings + "".join(f"{name}={value}\n" for name, value in changed.items()))
            compose(*restart)
            for name, value in changed.items():
                assert compose("exec", "-T", "worker-ocr", "printenv", name).strip() == value
            yield
        except BaseException:
            save_logs("before-ocr-restart")  # the restart below removes the container
            raise
        finally:
            ENV_FILE.write_text(settings)
            compose(*restart)

    def ocr_metric(self, sample: str) -> float:
        """A sample of the OCR worker's metrics, such as `name{label="x"}`; 0 when it isn't there."""
        text = compose("exec", "-T", "worker-ocr", "python", "-c",
                       "import urllib.request; print(urllib.request.urlopen("
                       "'http://localhost:9101/metrics', timeout=10).read().decode())")
        return next((float(line.rsplit(" ", 1)[1]) for line in text.splitlines()
                     if line.startswith(sample + " ")), 0.0)

    def log_entries(self, service: str, message: str, document_id: str | None = None) -> int:
        """Log lines of a service with this message, optionally only about one document's runs."""
        runs = [""] if document_id is None else [run for [run] in query(
            "select id from processing_runs where document_id = :'document'", document_id)]
        lines = compose("logs", "--no-log-prefix", service).splitlines()
        return sum(message in line and any(run in line for run in runs) for line in lines)

    # -- what must hold after every fault ------------------------------------
    def assert_consistent(self, document_id: str, *, pages: int, runs: int = 1) -> None:
        """Nothing lost, nothing stored twice, nothing left behind, and the system still works."""
        [counts] = query("""
            select (select count(*) from processing_runs where document_id = :'document'),
                (select count(*) from classification_predictions where document_id = :'document'),
                (select count(*) from audit_events
                    where action = 'prediction.recorded' and resource_id = :'document')""", document_id)
        assert [int(n) for n in counts] == [runs, 1, 1], "runs, predictions, prediction events"

        stored = query("""
            select p.page_number from document_pages p join processing_runs r on r.id = p.run_id
            where r.document_id = :'document' order by 1""", document_id)
        assert [int(number) for [number] in stored] == list(range(1, pages + 1))

        # A failed run keeps the stages it never reached as pending.
        unfinished = query("""
            select s.stage, s.status, r.status
            from stage_executions s join processing_runs r on r.id = s.run_id
            where r.document_id = :'document' and (r.status in ('queued', 'running')
                or s.status = 'running' or (s.status = 'pending' and r.status <> 'failed'))""", document_id)
        assert unfinished == []

        follow_up = self.finish(self.upload(small_document()), 60)
        assert follow_up["status"] == "IN_REVIEW", json.dumps(follow_up)

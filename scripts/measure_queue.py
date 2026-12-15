"""Measure how jobs move through the pipeline, on the disposable stack (scripts/check-stack.sh).

    scripts/check-stack.sh start AURORA_STAGE_LEASE_SECONDS=15 AURORA_STUCK_RUN_MINUTES=1
    .venv/bin/python scripts/measure_queue.py artifacts/queue-<name>.json
    scripts/check-stack.sh stop

Written for the move from Celery on Redis to PostgreSQL (docs/architecture/postgres-job-queue.md):
the same measurements before and after. It reads timestamps the database records itself, so
the client's polling doesn't count:

- **bursts:** 20 digital documents, then 6 two-page scans, uploaded one after the other.
  Per document: the wait until OCR starts, the wait between OCR and inference, and the total
  from the run's creation to the end of inference.
- **idle:** CPU seconds each container uses in 60 s without work, and the database connections.
- **recovery:** a 12-page scan whose OCR worker container is killed while it reads; the time
  until the document is processed, counted from the kill. It depends on the stage lease, so
  both measurements must use the same settings (the failure tests' ones above).

Nothing is changed in the database: the uploads go through the API, and the queries are read-only.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.failures.stack import FINAL, Stack, compose, query, scan, small_document, wait_until  # noqa: E402

TIMES = """
select extract(epoch from o.started_at - r.created_at),
       extract(epoch from i.started_at - o.finished_at),
       extract(epoch from i.finished_at - r.created_at)
from processing_runs r
join stage_executions o on o.run_id = r.id and o.stage = 'ocr'
join stage_executions i on i.run_id = r.id and i.stage = 'inference'
where r.document_id = :'document' and i.finished_at is not null
order by r.run_number desc limit 1"""


def summary(values: list[float]) -> dict:
    return {"median": round(statistics.median(values), 3), "max": round(max(values), 3),
            "min": round(min(values), 3)}


def burst(stack: Stack, documents: list[bytes], seconds: float) -> dict:
    started = time.monotonic()
    ids = [stack.upload(data) for data in documents]
    statuses = [stack.finish(document_id, seconds)["status"] for document_id in ids]
    wall = time.monotonic() - started
    rows = [query(TIMES, document_id) for document_id in ids]
    times = [[float(x) for x in row[0]] for row in rows if row]
    return {
        "documents": len(ids),
        "statuses": {s: statuses.count(s) for s in sorted(set(statuses))},
        "wall_seconds": round(wall, 2),
        "ocr_wait_seconds": summary([t[0] for t in times]),
        "handoff_seconds": summary([t[1] for t in times]),
        "total_seconds": summary([t[2] for t in times]),
    }


def cpu_seconds(service: str) -> float:
    out = compose("exec", "-T", service, "cat", "/sys/fs/cgroup/cpu.stat")
    usage = next(line for line in out.splitlines() if line.startswith("usage_usec"))
    return int(usage.split()[1]) / 1e6


def idle(seconds: float = 60) -> dict:
    services = [s for s in compose("ps", "--services", "--status", "running").split()
                if s not in ("web", "grafana", "prometheus", "mlflow", "backup", "minio")]
    before = {s: cpu_seconds(s) for s in services}
    time.sleep(seconds)
    used = {s: round(cpu_seconds(s) - before[s], 3) for s in services}
    [[connections]] = query("select count(*) from pg_stat_activity where datname = 'aurora'", "")
    return {"seconds": seconds, "cpu_seconds": used, "database_connections": int(connections)}


def recovery(stack: Stack) -> dict:
    document_id = stack.in_ocr(12)
    compose("kill", "worker-ocr")
    killed = time.monotonic()
    compose("start", "worker-ocr")
    document = wait_until(lambda: (d := stack.document(document_id))["status"] in FINAL and d,
                          600, "the document processed after the kill")
    return {"status": document["status"], "seconds_after_kill": round(time.monotonic() - killed, 1),
            "ocr_attempts": stack.ocr(document_id).attempts}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 64
    stack = Stack()
    stack.finish(stack.upload(small_document()), 120)  # warm up: models loaded, connections open
    result = {
        "idle": idle(),
        "digital": burst(stack, [small_document() for _ in range(20)], 300),
        "scans": burst(stack, [scan(2) for _ in range(6)], 600),
        "recovery": recovery(stack),
    }
    Path(sys.argv[1]).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""A service that is taken over tries to stop the other workers through Redis.

Run with `make failure-test`. Celery's remote control would obey anyone with the Redis password.
"""

from __future__ import annotations

from tests.failures.stack import compose, small_document

WORKERS = ("worker-ocr", "worker-inference", "worker-maintenance")

# Runs in the OCR worker, with only that worker's credentials.
SEND_COMMANDS = """
from app.core.queue import get_celery
control = get_celery().control
answers = [control.ping(timeout=3)]
answers += [control.cancel_consumer(q, reply=True, timeout=3) for q in ("ocr", "inference", "maintenance")]
answers.append(control.broadcast("shutdown", reply=True, timeout=3))
print(sum(len(a or []) for a in answers), "answers")
"""


def started() -> dict[str, str]:
    """When the main process of each worker started, in clock ticks since boot."""
    return {worker: compose("exec", "-T", worker, "cat", "/proc/1/stat").rsplit(")", 1)[1].split()[19]
            for worker in WORKERS}


def test_workers_ignore_remote_commands(stack):
    before = started()
    out = compose("exec", "-T", "worker-ocr", "python", "-c", SEND_COMMANDS)
    assert out.splitlines()[-1] == "0 answers"
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"
    assert started() == before, "a worker was restarted"

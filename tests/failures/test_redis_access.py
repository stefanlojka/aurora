"""A service that is taken over tries to harm the others through Redis.

Run with `make failure-test`. scripts/check-redis-users.sh checks the rights of all services.
No worker uses Redis any more; its users go in step 4 of docs/architecture/postgres-job-queue.md,
and this file with them.
"""

from __future__ import annotations

from tests.failures.stack import compose, small_document

# Runs in the OCR worker, with only that worker's credentials. Prints what Redis allowed.
ATTACKS = """
import redis
from app.core.config import get_settings
client = redis.Redis.from_url(get_settings().redis_url)
other = "aurora-worker-inference.unacked"
script = client.script_load("return redis.call('DEL', 'maintenance')")  # a right the worker has
for attack in (
    ("LPUSH", "maintenance", "{}"), ("LRANGE", "inference", 0, -1), ("RPOP", "inference"),
    ("BRPOP", "inference", 1), ("DEL", "inference"), ("HGETALL", other), ("HGET", other, "x"), ("DEL", other),
    ("PUBLISH", "/0.celery.pidbox", "{}"), ("SCAN", 0), ("KEYS", "*"), ("FLUSHALL",), ("FLUSHDB",),
    ("CONFIG", "SET", "maxmemory", "1"), ("CLIENT", "KILL", "TYPE", "normal"), ("ACL", "LIST"),
    ("EVAL", "return 1", 0), ("EVALSHA", script, 0), ("SHUTDOWN", "NOSAVE"),
):
    try:
        client.execute_command(*attack)
        print("allowed:", *attack)
    except redis.exceptions.ResponseError as error:
        # The second one is for a command inside a script.
        no_right = isinstance(error, redis.exceptions.NoPermissionError) or "ACL failure in script" in str(error)
        print("refused" if no_right else f"{attack[0]}: {error}")
"""


def test_the_ocr_worker_cannot_reach_the_others_through_redis(stack):
    stack.assert_nothing_refused()
    try:
        assert compose("exec", "-T", "worker-ocr", "python", "-c", ATTACKS).splitlines() == ["refused"] * 19
    finally:
        compose("exec", "-T", "redis", "redis-cli", "acl", "log", "reset")
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"

"""A service that is taken over tries to harm the others through Redis.

Run with `make failure-test`. scripts/check-redis-users.sh checks the rights of all services.
"""

from __future__ import annotations

from tests.failures.stack import ENV_FILE, compose, small_document

WORKERS = ("worker-ocr", "worker-inference", "worker-maintenance")

# Runs in the OCR worker, with the Redis password that may do everything.
REMOTE_COMMANDS = """
import os, sys
os.environ["AURORA_REDIS_URL"] = f"redis://:{sys.stdin.read().strip()}@redis:6379/0"
from app.core.queue import get_celery
control = get_celery().control
answers = [control.ping(timeout=3)]
answers += [control.cancel_consumer(q, reply=True, timeout=3) for q in ("ocr", "inference", "maintenance")]
answers.append(control.broadcast("shutdown", reply=True, timeout=3))
print(sum(len(a or []) for a in answers), "answers")
"""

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

# Runs in a worker, with only that worker's credentials and its own list of open messages. The
# queue matches the worker's rights, but no worker reads it.
PUT_BACK = """
import sys
from kombu import Queue
from app.core.queue import get_celery
queue = Queue(sys.argv[1] + "-probe", routing_key=sys.argv[1] + "-probe")
with get_celery().connection_for_write() as connection:
    channel = connection.channel()
    received = []
    connection.Producer(channel).publish("probe", routing_key=queue.name)
    with connection.Consumer(queue, callbacks=[lambda body, m: received.append(m)], channel=channel):
        connection.drain_events(timeout=5)
        channel.visibility_timeout = -1  # as if the worker had died with it an hour ago
        channel.qos._vrestore_count = 0
        channel.qos.restore_visible()
        connection.drain_events(timeout=5)
        received[1].requeue()
        connection.drain_events(timeout=5)
        received[2].ack()
    print(*[m.payload for m in received], channel._size(queue.name))
"""


def started() -> dict[str, str]:
    """When the main process of each worker started, in clock ticks since boot."""
    return {worker: compose("exec", "-T", worker, "cat", "/proc/1/stat").rsplit(")", 1)[1].split()[19]
            for worker in WORKERS}


def test_workers_ignore_remote_commands(stack):
    """Even from someone with full rights: Celery's remote control is off."""
    password = next(line.split("=", 1)[1] for line in ENV_FILE.read_text().splitlines()
                    if line.startswith("REDIS_PASSWORD="))
    before = started()
    out = compose("exec", "-T", "worker-ocr", "python", "-c", REMOTE_COMMANDS, stdin=password)
    assert out.splitlines()[-1] == "0 answers"
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"
    assert started() == before, "a worker was restarted"


def test_the_ocr_worker_cannot_reach_the_others_through_redis(stack):
    stack.assert_nothing_refused()
    try:
        assert compose("exec", "-T", "worker-ocr", "python", "-c", ATTACKS).splitlines() == ["refused"] * 19
    finally:
        compose("exec", "-T", "redis", "redis-cli", "acl", "log", "reset")
    assert stack.finish(stack.upload(small_document()), 60)["status"] == "IN_REVIEW"


def test_workers_can_put_unfinished_messages_back(stack):
    """After a crash or a shutdown. This is rare, so a missing right would go unnoticed."""
    for worker in WORKERS:
        out = compose("exec", "-T", worker, "python", "-c", PUT_BACK, worker.removeprefix("worker-"))
        assert out.splitlines()[-1] == "probe probe probe 0", worker
    stack.assert_nothing_refused()

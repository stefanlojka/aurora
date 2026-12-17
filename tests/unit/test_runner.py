"""workers/runner.py: time limits, replacing ended processes, stopping, metrics.

Each test starts the runner as the containers do, with the jobs of tests/unit/runner_jobs.py.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from workers.common import classify_error
from workers.runner import StageTimeLimit

ROOT = Path(__file__).resolve().parents[2]
JOB = "tests.unit.runner_jobs:JOB"


@pytest.fixture
def runner(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    started = []

    def start(*todo: str) -> subprocess.Popen:
        for n, what in enumerate(todo):
            (work / f"todo-{n}").write_text(what)
        env = {**os.environ, "RUNNER_TEST_DIR": str(work),
               "PROMETHEUS_MULTIPROC_DIR": str(tmp_path / "metrics"),
               "PYTHONPATH": f"{ROOT / 'backend'}:{ROOT}"}
        env.pop("WORKER_METRICS_PORT", None)
        process = subprocess.Popen(  # noqa: S603 - this interpreter and module
            [sys.executable, "-m", "workers.runner", JOB], cwd=ROOT, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        started.append(process)
        return process

    start.work = work
    start.metrics = tmp_path / "metrics"
    yield start
    for process in started:
        if process.poll() is None:
            process.kill()
            process.wait()


def wait_for(*paths: Path, seconds: float = 30) -> list[str]:
    """What is written in `paths` (a process id for an outcome), once they all exist."""
    deadline = time.monotonic() + seconds
    while not all(p.exists() and p.read_text() for p in paths):
        assert time.monotonic() < deadline, f"not there after {seconds} s: {[p.name for p in paths]}"
        time.sleep(0.1)
    return [p.read_text() for p in paths]


def stop(process: subprocess.Popen) -> str:
    process.send_signal(signal.SIGTERM)
    out, _ = process.communicate(timeout=30)
    assert process.returncode == 0, out
    return out


def test_every_piece_of_work_is_done_once(runner):
    process = runner(*["ok"] * 6)
    pids = wait_for(*(runner.work / f"done-{n}" for n in range(6)))
    stop(process)
    assert len(set(pids)) <= 2  # two processes, each taking one piece at a time
    assert not list(runner.work.glob("todo-*"))


def test_the_soft_limit_raises_inside_the_work_and_the_process_goes_on(runner):
    process = runner("sleep 30", "ok", "ok")
    started = time.monotonic()
    (timed_out,) = wait_for(runner.work / "timeout-0", seconds=10)
    assert time.monotonic() - started < 8
    wait_for(runner.work / "done-1", runner.work / "done-2")
    os.kill(int(timed_out), 0)  # still running
    out = stop(process)
    assert "ended" not in out and "killed" not in out


def test_a_process_that_ignores_the_soft_limit_is_killed_and_replaced(runner):
    process = runner("hang", "hang")
    wait_for(runner.work / "taken-0", runner.work / "taken-1")
    (runner.work / "todo-2").write_text("ok")
    (runner.work / "todo-3").write_text("ok")
    started = time.monotonic()
    wait_for(runner.work / "done-2", runner.work / "done-3", seconds=20)
    assert time.monotonic() - started < 15  # killed at the hard limit (2 s), not after the hang (60 s)
    out = stop(process)
    assert out.count("killed at its hard time limit") == 2


def test_a_crashed_process_is_replaced(runner):
    process = runner("crash", "crash", "ok", "ok")
    wait_for(runner.work / "done-2", runner.work / "done-3", seconds=30)
    out = stop(process)
    assert out.count("worker process ended; starting another") >= 2


def test_a_stop_lets_the_work_in_hand_finish_and_takes_no_more(runner):
    process = runner("sleep 0.8", "sleep 0.8")
    wait_for(runner.work / "taken-0", runner.work / "taken-1")
    (runner.work / "todo-2").write_text("ok")
    stop(process)
    assert (runner.work / "done-0").exists() and (runner.work / "done-1").exists()
    assert (runner.work / "todo-2").exists()


def test_metrics_of_the_children_are_kept_for_the_parent(runner):
    from prometheus_client import CollectorRegistry
    from prometheus_client.multiprocess import MultiProcessCollector

    process = runner(*["ok"] * 4)
    wait_for(*(runner.work / f"done-{n}" for n in range(4)))
    stop(process)
    registry = CollectorRegistry()
    MultiProcessCollector(registry, path=str(runner.metrics))
    assert registry.get_sample_value("aurora_ocr_pages_total", {"method": "test"}) == 4


def test_the_soft_limit_fails_the_attempt_as_retryable():
    assert issubclass(StageTimeLimit, BaseException)
    assert not issubclass(StageTimeLimit, Exception)
    assert classify_error(StageTimeLimit("soft time limit of 600 s reached"))[0] is True


def test_an_unknown_worker_is_refused():
    result = subprocess.run(
        [sys.executable, "-m", "workers.runner", "bogus"], cwd=ROOT, capture_output=True, text=True,
        timeout=60, check=False, env={**os.environ, "PYTHONPATH": f"{ROOT / 'backend'}:{ROOT}"})
    assert result.returncode == 64 and "usage" in result.stderr


def test_a_stop_still_ends_work_that_hangs(runner):
    process = runner("hang", "sleep 0.2")
    wait_for(runner.work / "taken-0", runner.work / "taken-1")
    started = time.monotonic()
    out = stop(process)
    assert time.monotonic() - started < 15  # the hard limit (2 s), not the hang (60 s)
    assert out.count("killed at its hard time limit") == 1 and "worker stopped" in out

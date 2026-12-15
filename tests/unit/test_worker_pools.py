"""The OCR and inference workers run under workers/runner.py, the maintenance worker in Celery's
prefork pool; these tests guard what that relies on (tests/unit/test_runner.py tests the runner)."""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

from app.core.config import TASK_KILL_GRACE_SECONDS, Settings
from workers import common
from workers.inference import tasks as inference_tasks
from workers.ocr import tasks

ROOT = Path(__file__).resolve().parents[2]


def test_stages_are_killed_before_their_lease_stops_renewing():
    """A hung stage must die before the lease lapses, or two attempts could overlap."""
    settings = Settings(_env_file=None, profile="test")
    assert tasks.JOB.soft_limit == settings.ocr_task_timeout_seconds
    assert tasks.JOB.hard_limit == settings.ocr_task_timeout_seconds + TASK_KILL_GRACE_SECONDS
    assert tasks.JOB.hard_limit < settings.stage_max_runtime_seconds
    job = inference_tasks.JOB
    assert job.soft_limit == settings.inference_timeout_seconds
    assert job.hard_limit == settings.inference_timeout_seconds + TASK_KILL_GRACE_SECONDS
    assert job.hard_limit < settings.stage_max_runtime_seconds
    # The per-page Tesseract timeout fits inside the whole-task budget.
    assert settings.ocr_timeout_seconds < settings.ocr_task_timeout_seconds


def test_configuration_cannot_let_the_lease_lapse_before_the_kill():
    with pytest.raises(ValueError, match=r"AURORA_OCR_TASK_TIMEOUT_SECONDS.*kill must come first"):
        Settings(_env_file=None, profile="test", ocr_task_timeout_seconds=900)
    with pytest.raises(ValueError, match=r"AURORA_INFERENCE_TIMEOUT_SECONDS.*kill must come first"):
        Settings(_env_file=None, profile="test", inference_timeout_seconds=900)
    with pytest.raises(ValueError, match="kill must come first"):
        Settings(_env_file=None, profile="test", stage_max_runtime_seconds=300)


@pytest.mark.parametrize(("worker", "dockerfile"), [
    ("ocr", "worker-ocr.Dockerfile"),
    ("inference", "worker-inference.Dockerfile"),
])
def test_stage_workers_are_started_by_the_runner(worker, dockerfile):
    """The runner enforces the time limits; started any other way, a stage could run unbounded."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert "command" not in compose["services"][f"worker-{worker}"]
    assert f'CMD ["python", "-m", "workers.runner", "{worker}"]' in (
        ROOT / "infrastructure/docker" / dockerfile
    ).read_text()


def test_the_maintenance_worker_is_started_with_the_prefork_pool():
    """Task time limits do not work in Celery's threads pool, so a silent switch would disable
    them without any error."""
    script = (ROOT / "workers/start-prefork.sh").read_text()
    assert "--pool prefork" in script
    assert "threads" not in script


def test_ocr_container_reaps_orphaned_tesseract_processes():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert compose["services"]["worker-ocr"].get("init") is True


def test_start_script_rejects_an_unknown_worker():
    result = subprocess.run(  # noqa: S603 - fixed shell and a script of this repository
        ["/bin/sh", str(ROOT / "workers/start-prefork.sh"), "bogus"],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 64 and "usage" in result.stderr


def test_forked_child_does_not_reuse_the_parents_database_pool():
    from app.core import db

    parent_engine = db.get_engine()
    common.reset_inherited_resources()
    assert db.get_engine() is not parent_engine


def test_metrics_of_child_processes_are_visible_to_the_parent(tmp_path):
    """Counters incremented in forked pool children (the maintenance worker's) must show up in the
    parent's endpoint,
    with a single heartbeat series per worker."""
    script = textwrap.dedent(
        """
        import json, os
        from app.core import metrics

        for _ in range(2):
            pid = os.fork()
            if pid == 0:
                metrics.OCR_PAGES.labels(method="ocr").inc(3)
                metrics.WORKER_HEARTBEAT.labels(worker="w").set(100)
                os._exit(0)
            os.waitpid(pid, 0)
        metrics.OCR_PAGES.labels(method="ocr").inc()
        metrics.WORKER_HEARTBEAT.labels(worker="w").set(200)

        samples = {}
        for family in metrics.registry().collect():
            for s in family.samples:
                samples.setdefault(s.name, []).append(s.value)
        print(json.dumps({
            "pages": samples.get("aurora_ocr_pages_total"),
            "heartbeat": samples.get("aurora_worker_last_heartbeat_timestamp"),
        }))
        """
    )
    env = {"PROMETHEUS_MULTIPROC_DIR": str(tmp_path), "PATH": "/usr/bin:/bin",
           "PYTHONPATH": str(ROOT / "backend") + ":" + str(ROOT)}
    out = subprocess.run(  # noqa: S603 - fixed interpreter and a script defined above
        [sys.executable, "-I", "-c", script], env=env, capture_output=True,
        text=True, timeout=60, check=True, cwd=ROOT,
    )
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["pages"] == [7.0]  # 3 + 3 from the children, 1 from the parent
    assert result["heartbeat"] == [200.0]  # one series, the maximum across processes


def test_the_maintenance_worker_alone_consumes_the_maintenance_queue():
    """Retention needs the maintenance worker's storage user (list and delete); the
    inference worker's can only read, so maintenance tasks must not land there."""
    script = (ROOT / "workers/start-prefork.sh").read_text()
    assert "app=workers.maintenance.app; queues=maintenance;" in script
    assert script.count("app=") == 1
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert compose["worker-maintenance"]["command"] == ["/app/workers/start-prefork.sh", "maintenance"]
    assert compose["scheduler"]["command"][:3] == ["celery", "-A", "workers.maintenance.app"]


@pytest.mark.parametrize(("name", "minute"), [
    ("aurora.maintenance.purge_expired", 0), ("aurora.maintenance.remove_old_run_files", 30),
    ("aurora.maintenance.remove_abandoned_uploads", 45)])
def test_cleanups_run_daily_on_the_maintenance_queue(name, minute):
    from celery.schedules import crontab

    from app.core.queue import QUEUE_MAINTENANCE, TASK_ROUTES, get_celery
    from workers.maintenance import tasks as maintenance

    conf = get_celery().conf
    entry = next(e for e in conf.beat_schedule.values() if e["task"] == name)
    assert entry["schedule"] == crontab(hour=3, minute=minute)
    assert conf.timezone == "UTC"
    assert TASK_ROUTES[name] == {"queue": QUEUE_MAINTENANCE}
    # Killed before the broker's visibility timeout, so it's never delivered twice at once.
    task = get_celery().tasks[name]
    assert task.time_limit == maintenance.PURGE_TIME_LIMIT_SECONDS + TASK_KILL_GRACE_SECONDS
    assert task.time_limit < conf.broker_transport_options["visibility_timeout"]


@pytest.mark.parametrize("setting", ["retention_days", "old_run_files_days"])
def test_retention_days_cannot_be_negative(setting):
    assert getattr(Settings(_env_file=None, profile="test", **{setting: 0}), setting) == 0
    with pytest.raises(ValueError, match=f"AURORA_{setting.upper()} must be >= 0"):
        Settings(_env_file=None, profile="test", **{setting: -1})


def test_workers_take_no_commands_from_redis():
    """Anyone with the Redis password could use them (tests/failures/test_redis_access.py)."""
    from app.core.queue import get_celery

    assert get_celery().conf.worker_enable_remote_control is False
    script = (ROOT / "workers/start-prefork.sh").read_text()
    command = script[script.index("exec celery"):]
    for flag in ("--without-gossip", "--without-mingle", "--without-heartbeat"):
        assert flag in command


def test_the_scheduler_sends_only_auroras_jobs(tmp_path):
    """Celery adds a cleanup job of its own unless results never expire. No worker reads its queue."""
    from app.core.queue import TASK_ROUTES, get_celery
    from workers.maintenance.beat import TickingScheduler

    scheduler = TickingScheduler(app=get_celery(), schedule_filename=str(tmp_path / "schedule"))
    sent = {entry.task for entry in scheduler.schedule.values()}
    scheduler.close()
    assert sent == {name for name, route in TASK_ROUTES.items() if route["queue"] == "maintenance"}

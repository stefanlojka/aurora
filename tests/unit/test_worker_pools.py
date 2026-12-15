"""All three workers run under workers/runner.py; these tests guard how they are started and
limited (tests/unit/test_runner.py tests the runner, tests/integration/test_schedule.py the
maintenance timetable)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from app.core.config import TASK_KILL_GRACE_SECONDS, Settings
from app.core.schedule import DailyAt, Every
from workers.inference import tasks as inference_tasks
from workers.maintenance import tasks as maintenance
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


def test_the_maintenance_worker_is_started_by_the_runner():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert compose["worker-maintenance"]["command"] == ["python", "-m", "workers.runner", "maintenance"]
    assert "scheduler" not in compose  # its timetable is in the database
    assert maintenance.JOB.hard_limit == maintenance.TIME_LIMIT_SECONDS + TASK_KILL_GRACE_SECONDS


def test_the_maintenance_timetable():
    """The reconciler every minute; the cleanups daily, apart from each other."""
    assert {
        "reconcile": Every(60), "purge_expired": DailyAt(3, 0),
        "remove_old_run_files": DailyAt(3, 30), "remove_abandoned_uploads": DailyAt(3, 45)} == maintenance.SCHEDULES


@pytest.mark.parametrize(("now", "expected"), [
    (datetime(2026, 12, 15, 2, 59, tzinfo=UTC), datetime(2026, 12, 15, 3, 0, tzinfo=UTC)),
    (datetime(2026, 12, 15, 3, 0, tzinfo=UTC), datetime(2026, 12, 16, 3, 0, tzinfo=UTC)),
    (datetime(2026, 12, 31, 23, 0, tzinfo=UTC), datetime(2027, 1, 1, 3, 0, tzinfo=UTC)),
])
def test_a_daily_job_runs_next_at_its_time(now, expected):
    assert DailyAt(3, 0).next_after(now) == expected
    assert DailyAt(3, 0).first_run(now) == expected


def test_an_interval_job_runs_at_once_then_after_its_interval():
    now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    assert Every(60).first_run(now) == now
    assert (Every(60).next_after(now) - now).total_seconds() == 60
    assert (str(Every(60)), str(DailyAt(3, 5))) == ("every 60 s", "daily at 03:05 UTC")


def test_ocr_container_reaps_orphaned_tesseract_processes():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert compose["services"]["worker-ocr"].get("init") is True


def test_each_tesseract_uses_one_thread():
    """Without the limit, two pages read at once took 2.6 times as long as one (ADR 0004)."""
    dockerfile = (ROOT / "infrastructure/docker/worker-ocr.Dockerfile").read_text()
    assert "OMP_THREAD_LIMIT=1" in dockerfile.split("RUN ", 1)[0]
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert "OMP_THREAD_LIMIT" not in compose["services"]["worker-ocr"].get("environment", {})


@pytest.mark.parametrize("setting", ["retention_days", "old_run_files_days"])
def test_retention_days_cannot_be_negative(setting):
    assert getattr(Settings(_env_file=None, profile="test", **{setting: 0}), setting) == 0
    with pytest.raises(ValueError, match=f"AURORA_{setting.upper()} must be >= 0"):
        Settings(_env_file=None, profile="test", **{setting: -1})

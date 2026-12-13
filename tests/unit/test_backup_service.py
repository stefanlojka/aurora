"""When the daily service makes a backup, which ones it removes, and what it reports
(workers/backup/service.py, folder.py). The failure tests run it in the stack."""

from __future__ import annotations

import os
import re
import subprocess
import time
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import pytest
import yaml
from prometheus_client import CollectorRegistry, generate_latest

from app.core.storage import StorageUnreachable
from tests.unit.test_backup import CAT, KEY, FakeStorage, dump_of
from workers.backup import folder, healthcheck, service

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)  # a Wednesday
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


@pytest.fixture
def target(tmp_path):
    (tmp_path / folder.MARKER).touch()
    return tmp_path


def put(target: Path, *moments: datetime) -> list[Path]:
    paths = [target / folder.name_for(m) for m in moments]
    for path in paths:
        path.write_bytes(b"backup")
    return paths


def look(target: Path, **options) -> None:
    service.run_once(target, KEY, FakeStorage({"originals/a": b"x"}),
                     **{"dump": dump_of(b"database"), "encrypt": CAT, **options})


def count(target: Path) -> int:
    return len(folder.backups(target))


def test_the_first_look_makes_a_backup_and_the_next_one_does_not(target):
    look(target)
    look(target)
    assert count(target) == 1


@pytest.mark.parametrize(("age", "made"), [(23 * HOUR, 0), (25 * HOUR, 1), (5 * DAY, 1)])
def test_a_missed_day_is_made_up_for_at_the_next_look(target, age, made):
    put(target, datetime.now(UTC) - age)
    look(target)
    assert count(target) == 1 + made


def test_a_backup_dated_in_the_future_does_not_stop_the_backups(target):
    """The computer's clock was wrong for a while."""
    [wrong] = put(target, datetime.now(UTC) + 400 * DAY)
    look(target)
    assert count(target) == 2 and wrong.exists()


def test_a_week_of_daily_and_four_weekly_backups_are_kept(target):
    """Two months, day by day, with one backup a day."""
    for day in range(60):
        today = NOW + day * DAY
        put(target, today)
        for path in folder.expired(target, today):
            path.unlink()
        ages = sorted((today - made).days for made in folder.backups(target).values())
        assert [a for a in ages if a < 7] == list(range(min(day + 1, 7)))
        assert len(ages) <= 11 and ages[-1] < 35
        if day >= 35:
            weekly = [a for a in ages if a >= 7]
            assert len(weekly) == 4 and {b - a for a, b in pairwise(weekly)} == {7}


def test_a_backup_made_by_hand_is_kept_for_a_week_too(target):
    """Made before an update, on a day that also has the daily one."""
    by_hand, *_ = put(target, NOW - 6 * DAY - 5 * HOUR, *(NOW - day * DAY for day in range(7)))
    assert folder.expired(target, NOW) == []
    assert folder.expired(target, NOW + DAY) == [by_hand]


def test_one_new_backup_does_not_cost_the_old_ones(target):
    """After a long break, or on a new machine that isn't restored yet: the new one may be empty."""
    today = datetime.now(UTC)
    old = put(target, *(today - day * DAY for day in range(60, 70)))
    look(target)
    assert [path.exists() for path in old] == [True] * 6 + [False] * 4
    put(target, *(today - hours * HOUR for hours in range(1, 7)))
    look(target)
    assert count(target) == 7 and not any(path.exists() for path in old)


def test_the_new_backup_counts_when_old_ones_are_removed(target, monkeypatch):
    """Its time is later than the start of the look."""
    def create(target, *_args, **_options):
        time.sleep(1.1)
        return put(target, datetime.now(UTC))[0], 1

    monkeypatch.setattr(service, "create", create)
    old = put(target, *(datetime.now(UTC) - day * DAY for day in range(60, 70)))
    look(target)
    assert [path.exists() for path in old] == [True] * 6 + [False] * 4


def test_old_backups_stay_when_a_new_one_fails(target):
    old = put(target, *(datetime.now(UTC) - day * DAY for day in range(60, 68)))
    with pytest.raises(service.BackupError):
        look(target, dump=dump_of(b"", code=1))
    assert sorted(folder.backups(target)) == sorted(old)
    look(target)
    assert count(target) == 7 and not old[-1].exists()


def test_only_its_own_files_are_removed(target):
    """The folder may hold other things, such as the unencrypted backups made until 2026-12-13."""
    put(target, datetime.now(UTC))
    other = [target / name for name in ("20200101T000000Z", "aurora-20200101T000000Z.tar.age.txt", "notes.txt",
                                        "aurora-20209999T000000Z.tar.age", "my-aurora-20200101T000000Z.tar.age")]
    for path in other:
        path.touch()
    look(target)
    assert all(path.exists() for path in other)


def test_what_a_crash_left_behind_is_removed_after_a_day(target):
    put(target, datetime.now(UTC))
    fresh, stale = (target / folder.partial_for(folder.name_for(NOW + i * HOUR)) for i in (0, 1))
    for path in (fresh, stale):
        path.touch()
    long_ago = time.time() - 2 * 24 * 3600
    os.utime(stale, (long_ago, long_ago))
    look(target)
    assert fresh.exists() and not stale.exists()


@pytest.mark.parametrize("failure", [StorageUnreachable("down"), RuntimeError("a bug")])
def test_a_failure_is_logged_and_the_service_goes_on(target, failure, caplog):
    options = {"dump": dump_of(b"database"), "encrypt": CAT}
    assert service.check(target, KEY, FakeStorage({"originals/a": failure}), **options) is False
    assert "backup failed" in caplog.text
    assert service.check(target, KEY, FakeStorage({"originals/a": b"x"}), **options) is True


def metrics(target: Path, enabled: bool = True) -> dict[str, float]:
    registry = CollectorRegistry()
    registry.register(service.BackupMetrics(target, enabled))
    return {name: float(value) for name, value in
            re.findall(r"^(aurora_\w+) (\S+)$", generate_latest(registry).decode(), re.M)}


def test_the_metrics_show_the_newest_backup_whoever_made_it(target):
    assert metrics(target) == {"aurora_backup_enabled": 1, "aurora_backup_last_success_timestamp_seconds": 0}
    yesterday = datetime.now(UTC).replace(microsecond=0) - DAY
    put(target, yesterday - DAY, yesterday)
    last = "aurora_backup_last_success_timestamp_seconds"
    assert metrics(target)[last] == yesterday.timestamp()
    (target / folder.MARKER).unlink()
    assert metrics(target)[last] == 0  # not the real folder
    assert metrics(target / "gone")[last] == 0


def test_without_a_key_backups_are_reported_as_off_and_never_as_overdue(target):
    assert metrics(target, enabled=False) == {"aurora_backup_enabled": 0}


def test_the_health_check_follows_the_newest_backup(target, monkeypatch, capsys):
    monkeypatch.setattr(folder, "TARGET", target)
    monkeypatch.delenv("AURORA_BACKUP_PUBLIC_KEY", raising=False)
    assert healthcheck.main() == 0  # off
    monkeypatch.setenv("AURORA_BACKUP_PUBLIC_KEY", KEY)
    assert healthcheck.main() == 1
    assert "there is no backup" in capsys.readouterr().out
    put(target, datetime.now(UTC) - 37 * HOUR)
    assert healthcheck.main() == 1
    assert "37 h old" in capsys.readouterr().out
    being_written = target / folder.partial_for(folder.name_for(datetime.now(UTC)))
    being_written.touch()
    assert healthcheck.main() == 0  # the missed one is being made up for
    stuck = time.time() - 600
    os.utime(being_written, (stuck, stuck))
    assert healthcheck.main() == 1
    put(target, datetime.now(UTC) - 35 * HOUR)
    assert healthcheck.main() == 0
    (target / folder.MARKER).unlink()
    assert healthcheck.main() == 1


def test_the_alert_the_health_check_and_the_service_agree():
    rules = yaml.safe_load((ROOT / "infrastructure/monitoring/prometheus/alerts.yml").read_text())
    overdue = next(r for g in rules["groups"] for r in g["rules"] if r["alert"] == "AuroraBackupOverdue")
    assert f"> {folder.MAX_AGE // HOUR} * 3600" in overdue["expr"]
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["backup"]
    assert compose["healthcheck"]["test"][-2:] == ["-m", "workers.backup.healthcheck"]
    scraped = (ROOT / "infrastructure/monitoring/prometheus/prometheus.yml").read_text()
    assert f"backup:{compose['environment']['WORKER_METRICS_PORT']}" in scraped


def prepare(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(ROOT / "scripts" / "backup-folder.sh"), *args],  # noqa: S603 - our own script
                          capture_output=True, text=True, check=False)


def test_the_script_marks_an_existing_folder_and_never_creates_another(tmp_path):
    done = prepare(str(tmp_path))
    assert (done.returncode, done.stdout) == (0, f"{tmp_path.resolve()}\n")
    assert folder.is_connected(tmp_path)
    assert prepare(str(tmp_path)).returncode == 0  # again
    missing = prepare(str(tmp_path / "disk"))
    assert missing.returncode == 1 and "doesn't exist" in missing.stderr
    assert not (tmp_path / "disk").exists()

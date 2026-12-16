"""The maintenance worker's timetable in the database (app/core/schedule.py, workers/maintenance/tasks.py)."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core import schedule
from app.core.db import utcnow
from app.core.schedule import DailyAt, Every, ScheduledJob
from workers.maintenance import tasks as maintenance

pytestmark = pytest.mark.integration

TIMETABLE = {"often": Every(60), "nightly": DailyAt(3, 0)}


def row(session, name: str) -> ScheduledJob:
    session.expire_all()
    return session.get(ScheduledJob, name)


def overdue(session, name: str, by: timedelta) -> None:
    session.execute(update(ScheduledJob).where(ScheduledJob.name == name).values(next_run_at=utcnow() - by))
    session.commit()


def test_new_jobs_start_with_their_first_run(maintenance_sessions, session):
    before = utcnow()
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
    assert before <= row(session, "often").next_run_at <= utcnow()  # at once
    assert row(session, "nightly").next_run_at == DailyAt(3, 0).next_after(before)
    assert row(session, "nightly").schedule == "daily at 03:00 UTC"


def test_a_due_job_is_taken_once_until_its_next_run(maintenance_sessions, session):
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
        assert schedule.claim_due(s, TIMETABLE) == "often"
        assert schedule.claim_due(s, TIMETABLE) is None
    job = row(session, "often")
    assert timedelta(seconds=59) < job.next_run_at - job.last_started_at <= timedelta(seconds=60)


def test_a_restart_neither_repeats_nor_moves_a_job(maintenance_sessions, session):
    """The rows are kept: a new process doesn't run what another has just run."""
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
        assert schedule.claim_due(s, TIMETABLE) == "often"
    planned = row(session, "often").next_run_at
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
        assert schedule.claim_due(s, TIMETABLE) is None
    assert row(session, "often").next_run_at == planned


def test_a_changed_schedule_starts_afresh(maintenance_sessions, session):
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
        schedule.ensure(s, {**TIMETABLE, "nightly": DailyAt(4, 15)})
    job = row(session, "nightly")
    assert (job.schedule, job.next_run_at.hour, job.next_run_at.minute) == ("daily at 04:15 UTC", 4, 15)


def test_many_processes_take_each_due_job_once(maintenance_sessions, session):
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
    overdue(session, "nightly", timedelta(minutes=5))
    taken, start = [], threading.Barrier(6)

    def worker():
        with maintenance_sessions() as s:
            start.wait()
            while (name := schedule.claim_due(s, TIMETABLE)) is not None:
                taken.append(name)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(taken) == ["nightly", "often"]


def test_a_nightly_run_late_by_hours_still_runs(maintenance_sessions, session):
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
        overdue(session, "nightly", timedelta(hours=5))
        assert {schedule.claim_due(s, TIMETABLE), schedule.claim_due(s, TIMETABLE)} == {"often", "nightly"}
    job = row(session, "nightly")
    assert job.next_run_at == DailyAt(3, 0).next_after(job.last_started_at)


def test_a_nightly_run_missed_by_more_than_23_hours_is_skipped(maintenance_sessions, session):
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
        assert schedule.claim_due(s, TIMETABLE) == "often"
        overdue(session, "nightly", timedelta(hours=30))
        assert schedule.claim_due(s, TIMETABLE) is None
    job = row(session, "nightly")
    assert (job.last_outcome, job.last_started_at) == ("skipped", None)
    assert job.next_run_at == DailyAt(3, 0).next_after(job.last_finished_at)


def test_a_job_no_longer_in_the_timetable_is_never_taken(maintenance_sessions, session):
    with maintenance_sessions() as s:
        schedule.ensure(s, TIMETABLE)
        assert schedule.claim_due(s, {"nightly": DailyAt(3, 0)}) is None
    assert row(session, "often").last_started_at is None


@pytest.fixture
def worker(maintenance_sessions, monkeypatch):
    """The maintenance worker's take and run, with its database rights."""
    monkeypatch.setattr(maintenance, "new_session", maintenance_sessions)
    monkeypatch.setattr(maintenance, "_ensured", False)
    return maintenance


def test_the_worker_runs_the_reconciler_at_once_and_records_it(worker, session):
    assert worker.take() == "reconcile"
    assert worker.run("reconcile") == "succeeded"
    job = row(session, "reconcile")
    assert (job.last_outcome, job.last_error) == ("succeeded", None)
    assert job.last_finished_at >= job.last_started_at
    assert worker.take() is None  # the cleanups wait for the night
    assert session.scalars(select(ScheduledJob.name).order_by(ScheduledJob.name)).all() == sorted(worker.SCHEDULES)


def test_a_failed_job_is_recorded_and_the_worker_goes_on(worker, session, monkeypatch):
    def broken():
        raise ConnectionError("object storage timeout")

    monkeypatch.setitem(worker.TIMETABLE, "reconcile", (Every(60), broken))
    assert worker.take() == "reconcile"
    assert worker.run("reconcile") == "failed"
    job = row(session, "reconcile")
    assert job.last_outcome == "failed" and "object storage timeout" in job.last_error


@pytest.mark.parametrize(("name", "result", "outcome"), [
    ("purge_expired", {"deleted": 3, "failed": 1}, "failed"),
    ("purge_expired", {"deleted": 3, "failed": 0}, "succeeded"),
    ("reconcile", {"failed": 2, "errors": 0}, "succeeded"),  # gave up on two documents, as it should
    ("reconcile", {"failed": 0, "errors": 1}, "failed"),
])
def test_a_job_that_left_something_undone_failed(worker, session, monkeypatch, name, result, outcome):
    worker.take()  # adds the timetable
    when, _ = worker.TIMETABLE[name]
    monkeypatch.setitem(worker.TIMETABLE, name, (when, lambda: result))
    assert worker.run(name) == outcome
    job = row(session, name)
    assert job.last_outcome == outcome and bool(job.last_error) == (outcome == "failed")

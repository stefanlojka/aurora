"""The maintenance worker's timetable, kept in the database (table `scheduled_jobs`).

It replaces Celery beat (docs/architecture/postgres-job-queue.md, step 3). Each job has a row with
the time of its next run. A worker process takes a due job with SELECT … FOR UPDATE SKIP LOCKED,
moves its next run on and commits, and only then runs it. So two processes, or two containers,
never run the same occurrence, and a restart doesn't repeat one. A run that ends early (a crash,
a kill) isn't repeated either: every job resumes where the last one stopped, so the next run
catches up.

A daily run more than 23 hours late (the worker was down) is skipped, as it was with Celery.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import DateTime, String, Text, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, utcnow

log = logging.getLogger("aurora.schedule")

MISSED_AFTER = timedelta(hours=23)


@dataclass(frozen=True)
class Every:
    """Every so many seconds, counted from the end of the previous wait; the first at once."""

    seconds: float

    def first_run(self, now: datetime) -> datetime:
        return now

    def next_after(self, moment: datetime) -> datetime:
        return moment + timedelta(seconds=self.seconds)

    def __str__(self) -> str:
        return f"every {self.seconds:g} s"


@dataclass(frozen=True)
class DailyAt:
    """Once a day at this time (UTC). Skipped when more than 23 hours late."""

    hour: int
    minute: int

    def first_run(self, now: datetime) -> datetime:
        return self.next_after(now)

    def next_after(self, moment: datetime) -> datetime:
        today = moment.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        return today if today > moment else today + timedelta(days=1)

    def __str__(self) -> str:
        return f"daily at {self.hour:02d}:{self.minute:02d} UTC"


Schedule = Every | DailyAt


class ScheduledJob(Base):
    """One job of the timetable: when it runs next, and how its last run went."""

    __tablename__ = "scheduled_jobs"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    # The schedule the row was made for, as text. When the code's changes, the job starts afresh.
    schedule: Mapped[str] = mapped_column(String(100), nullable=False)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # succeeded | failed | skipped
    last_outcome: Mapped[str | None] = mapped_column(String(20))
    last_error: Mapped[str | None] = mapped_column(Text)


def ensure(session: Session, timetable: Mapping[str, Schedule]) -> None:
    """Add the jobs that have no row yet, and start a job whose schedule changed afresh.

    Safe to run from several processes at once. Rows of jobs no longer in the timetable stay,
    and are never taken.
    """
    now = utcnow()
    for name, schedule in timetable.items():
        session.execute(insert(ScheduledJob)
                        .values(name=name, schedule=str(schedule), next_run_at=schedule.first_run(now))
                        .on_conflict_do_nothing(index_elements=["name"]))
        session.execute(update(ScheduledJob)
                        .where(ScheduledJob.name == name, ScheduledJob.schedule != str(schedule))
                        .values(schedule=str(schedule), next_run_at=schedule.first_run(now)))
    session.commit()


def claim_due(session: Session, timetable: Mapping[str, Schedule]) -> str | None:
    """The name of a job that is due, now moved on to its next run; None when none is due."""
    while True:
        now = utcnow()
        row = session.scalar(
            select(ScheduledJob)
            .where(ScheduledJob.name.in_(list(timetable)), ScheduledJob.next_run_at <= now)
            .order_by(ScheduledJob.next_run_at)
            .limit(1)
            .with_for_update(skip_locked=True))
        if row is None:
            session.rollback()
            return None
        schedule = timetable[row.name]
        late = now - row.next_run_at
        row.next_run_at = schedule.next_after(now)
        if isinstance(schedule, DailyAt) and late > MISSED_AFTER:
            row.last_outcome, row.last_error, row.last_finished_at = "skipped", None, now
            session.commit()
            log.warning("missed run skipped", extra={"job": row.name, "late_s": round(late.total_seconds())})
            continue
        row.last_started_at = now
        session.commit()
        return row.name


def record_end(session: Session, name: str, outcome: str, error: str | None = None) -> None:
    session.execute(update(ScheduledJob).where(ScheduledJob.name == name)
                    .values(last_finished_at=utcnow(), last_outcome=outcome, last_error=error))
    session.commit()

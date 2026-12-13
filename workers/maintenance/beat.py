"""Celery beat's scheduler, recording each tick for the container's health check."""

from __future__ import annotations

from celery.beat import PersistentScheduler

from workers import healthcheck


class TickingScheduler(PersistentScheduler):
    """PersistentScheduler that touches healthcheck.BEAT_FILE on every tick."""

    def tick(self, *args, **kwargs):
        delay = super().tick(*args, **kwargs)
        healthcheck.BEAT_FILE.touch()
        return delay

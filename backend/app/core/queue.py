"""Redis, which only the API's health check still reaches (until step 4 of
docs/architecture/postgres-job-queue.md).

The OCR and inference work is queued in the stage table (`app.workflows.processing.enqueue` and
`claim_next`), and the maintenance jobs in `scheduled_jobs` (`app.core.schedule`).
"""

from __future__ import annotations

from app.core.config import get_settings


def ping_broker() -> bool:
    import redis

    try:
        return bool(redis.Redis.from_url(get_settings().redis_url, socket_timeout=2).ping())
    except redis.RedisError:
        return False

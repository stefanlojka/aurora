"""Periodic maintenance: recover lost messages and expired worker leases."""

from __future__ import annotations

from app.core.config import get_settings
from app.core.queue import TASK_RECONCILE, CeleryDispatcher, get_celery
from app.workflows import pipeline
from workers.common import new_session

celery = get_celery()


@celery.task(name=TASK_RECONCILE)
def reconcile() -> dict:
    session = new_session()
    try:
        return pipeline.reconcile(session, CeleryDispatcher(), get_settings())
    finally:
        session.close()

"""Celery entrypoint for the maintenance worker and the beat scheduler.

    celery -A workers.maintenance.app worker -Q maintenance
    celery -A workers.maintenance.app beat

The maintenance worker reconciles stuck runs and deletes expired documents, so its
object-storage user may list and delete, but not read or write, documents.
"""

from celery.signals import worker_ready

from app.core.config import get_settings
from app.core.queue import get_celery
from workers.common import install_logging, install_prefork_hooks, setup_worker
from workers.maintenance import tasks  # noqa: F401 - registers tasks

SERVICE = "aurora-worker-maintenance"

celery = get_celery()
celery.conf.worker_redirect_stdouts = False
# Logs carry the container's own name: the scheduler runs beat from this module too.
install_logging(get_settings().service_name)
install_prefork_hooks()


@worker_ready.connect
def _ready(**_kwargs) -> None:
    setup_worker(SERVICE)

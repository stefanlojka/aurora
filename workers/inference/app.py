"""Celery entrypoint for the inference worker.

    celery -A workers.inference.app worker -Q inference
"""

from celery.signals import worker_ready

from app.core.queue import get_celery
from workers.common import install_logging, install_prefork_hooks, setup_worker
from workers.inference import tasks

celery = get_celery()
celery.conf.worker_redirect_stdouts = False
install_logging(tasks.SERVICE)
install_prefork_hooks()


@worker_ready.connect
def _ready(**_kwargs) -> None:
    setup_worker(tasks.SERVICE)

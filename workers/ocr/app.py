"""Celery entrypoint for the OCR worker: `celery -A workers.ocr.app worker -Q ocr`."""

from celery.signals import worker_ready

from app.core.queue import get_celery
from workers.common import install_logging, install_prefork_hooks, setup_worker
from workers.ocr import tasks

celery = get_celery()
celery.conf.worker_redirect_stdouts = False
install_logging(tasks.SERVICE)
install_prefork_hooks()


@worker_ready.connect
def _ready(**_kwargs) -> None:
    setup_worker(tasks.SERVICE)

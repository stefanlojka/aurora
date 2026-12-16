from __future__ import annotations

import logging
from collections.abc import Iterator

from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import current_principal, get_db, unqueued_db
from app.core import metrics
from app.core.certificates import certificate_ends
from app.core.config import get_settings
from app.core.db import get_engine, utcnow
from app.core.storage import get_storage
from app.documents.models import Document, DocumentStatus
from app.identity.policy import Principal
from app.workflows import processing, queries
from app.workflows.schemas import DOCUMENT_TYPES

log = logging.getLogger(__name__)
router = APIRouter(tags=["system"])

# Waiting for or in processing; every other status waits for a person or is final.
UNFINISHED = ["RECEIVED", "QUEUED", "OCR_RUNNING", "OCR_COMPLETED", "INFERENCE_RUNNING"]


@router.get("/health/live")
def live() -> dict:
    """Liveness: the process is running."""
    return {"status": "ok"}


@router.get("/health/ready")
def ready(response: Response) -> dict:
    """Readiness: all hard dependencies are reachable."""
    checks = {}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"
    checks["object_storage"] = "ok" if get_storage().ping() else "unavailable"
    healthy = all(v == "ok" for v in checks.values())
    response.status_code = 200 if healthy else 503
    return {"status": "ok" if healthy else "degraded", "checks": checks}


@router.get("/metrics", include_in_schema=False)
def prometheus_metrics(session: Session = Depends(unqueued_db)) -> Response:
    state = CollectorRegistry()
    state.register(_State(session))
    text_format = generate_latest(metrics.registry()) + generate_latest(state)
    return Response(text_format, media_type=CONTENT_TYPE_LATEST)


class _State:
    """What is true now, read from its source for each scrape: the backlog, and what can be reached.

    Not `Gauge` objects, which keep their last value: a number that can't be read is left out
    instead, and the counters are still served.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def describe(self) -> list:
        return []  # keeps `register` from calling `collect` once more

    def collect(self) -> Iterator[GaugeMetricFamily]:
        reachable = GaugeMetricFamily(
            "aurora_dependency_up", "Whether the API can reach it (1) or not (0)", labels=["dependency"])
        try:
            yield from self._documents()
            reachable.add_metric(["database"], 1)
        except OperationalError:
            log.warning("metrics without the database")
            reachable.add_metric(["database"], 0)
        reachable.add_metric(["storage"], int(get_storage().ping()))
        yield reachable
        ends = GaugeMetricFamily(
            "aurora_certificate_expiry_timestamp_seconds",
            "When the certificate that the server shows now ends", labels=["server"])
        for server, end in certificate_ends.read(get_settings().certificate_address_list).items():
            ends.add_metric([server], end)
        yield ends

    def _documents(self) -> list[GaugeMetricFamily]:
        visible = Document.deleted_at.is_(None)
        counts = dict(self._session.execute(
            select(Document.status, func.count()).where(visible).group_by(Document.status)).all())
        oldest = self._session.scalar(select(func.min(Document.updated_at)).where(
            visible, Document.status.in_(UNFINISHED)))
        by_status = GaugeMetricFamily("aurora_documents_by_status", "Documents per status", labels=["status"])
        for status in DocumentStatus:
            by_status.add_metric([status.value], counts.get(status.value, 0))
        age = GaugeMetricFamily(
            "aurora_oldest_pending_job_age_seconds", "Age of the oldest unfinished processing run",
            value=max((utcnow() - oldest).total_seconds(), 0) if oldest else 0)
        waiting = GaugeMetricFamily("aurora_queue_depth", "Stages ready for a worker that none has taken yet",
                                    labels=["queue"])
        for stage, ready in processing.ready_counts(self._session).items():
            waiting.add_metric([stage], ready)
        return [by_status, age, waiting]


@router.get("/api/v1/overview", tags=["overview"])
def overview(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_db)
) -> dict:
    return queries.overview(session, principal)


@router.get("/api/v1/document-types", tags=["overview"])
def document_types(_: Principal = Depends(current_principal)) -> dict:
    return {k: [f.__dict__ for f in v] for k, v in DOCUMENT_TYPES.items()}

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.core import metrics
from app.core.db import get_db, get_engine, utcnow
from app.core.queue import ping_broker, queue_depths
from app.core.storage import get_storage
from app.documents.models import Document
from app.identity.policy import Principal
from app.workflows import queries
from app.workflows.schemas import DOCUMENT_TYPES

log = logging.getLogger(__name__)
router = APIRouter(tags=["system"])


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
    checks["broker"] = "ok" if ping_broker() else "unavailable"
    checks["object_storage"] = "ok" if get_storage().ping() else "unavailable"
    healthy = all(v == "ok" for v in checks.values())
    response.status_code = 200 if healthy else 503
    return {"status": "ok" if healthy else "degraded", "checks": checks}


@router.get("/metrics", include_in_schema=False)
def prometheus_metrics(session: Session = Depends(get_db)) -> Response:
    # Business gauges are computed at scrape time from the source of truth.
    try:
        for queue, depth in queue_depths().items():
            metrics.QUEUE_DEPTH.labels(queue=queue).set(depth)
    except Exception:
        log.warning("queue depth unavailable")
    rows = session.execute(
        select(Document.status, func.count())
        .where(Document.deleted_at.is_(None))
        .group_by(Document.status)
    ).all()
    for status, count in rows:
        metrics.DOCUMENTS_BY_STATUS.labels(status=status).set(count)
    oldest = session.scalar(
        select(func.min(Document.updated_at)).where(
            Document.deleted_at.is_(None),
            Document.status.in_(["RECEIVED", "QUEUED", "OCR_RUNNING", "OCR_COMPLETED",
                                 "INFERENCE_RUNNING"]),
        )
    )
    metrics.OLDEST_PENDING_AGE.set((utcnow() - oldest).total_seconds() if oldest else 0)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/api/v1/overview", tags=["overview"])
def overview(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_db)
) -> dict:
    return queries.overview(session, principal)


@router.get("/api/v1/document-types", tags=["overview"])
def document_types(_: Principal = Depends(current_principal)) -> dict:
    return {k: [f.__dict__ for f in v] for k, v in DOCUMENT_TYPES.items()}

"""OCR worker: text and layout extraction for one processing run."""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.core import metrics
from app.core.config import TASK_KILL_GRACE_SECONDS, get_settings
from app.core.queue import TASK_OCR, CeleryDispatcher, get_celery
from app.core.storage import get_storage, ocr_artifact_key, page_image_key
from app.documents.models import Document
from app.workflows import processing
from app.workflows.contracts import OcrOutput, PageResult
from app.workflows.processing import StageTicket
from ml.preprocessing import ocr
from workers.common import PermanentError, new_session, run_stage

log = logging.getLogger("aurora.worker.ocr")
celery = get_celery()
SERVICE = "aurora-worker-ocr"


def extract_text(ticket: StageTicket) -> OcrOutput:
    settings = get_settings()
    storage = get_storage()
    session = new_session()
    try:
        document = session.get(Document, ticket.document_id)
        storage_key, content_type = document.storage_key, document.content_type
    finally:
        session.close()

    data = storage.get(storage.buckets.originals, storage_key)
    pages = ocr.extract(
        data,
        content_type,
        dpi=settings.ocr_render_dpi,
        language=settings.ocr_language,
        timeout=settings.ocr_timeout_seconds,
        second_language=settings.ocr_second_language or None,
    )
    if not any(p.text.strip() for p in pages):
        raise PermanentError("no text could be extracted from any page")

    doc_id, run_id = str(ticket.document_id), str(ticket.run_id)
    results = []
    for page in pages:
        image_key = None
        if page.image_png:
            image_key = page_image_key(doc_id, run_id, page.page_number)
            storage.put(storage.buckets.derived, image_key, page.image_png, "image/png")
        metrics.OCR_PAGES.labels(method=page.method).inc()
        if page.second is not None:
            failed = page.second.error is not None
            metrics.OCR_SECOND_READINGS.labels(outcome="failed" if failed else "read").inc()
            if failed:
                log.warning("second reading failed; the page's names get no warning about it",
                            extra={"run_id": run_id, "page": page.page_number,
                                   "error": page.second.error})
        results.append(
            PageResult(
                page_number=page.page_number,
                text=page.text,
                method=page.method,
                ocr_confidence=page.confidence,
                width=page.width,
                height=page.height,
                image_key=image_key,
            )
        )
    artifact_key = ocr_artifact_key(doc_id, run_id)
    artifact = {
        "document_id": doc_id,
        "run_id": run_id,
        "engine": engine_name(),
        "pages": [p.to_artifact() for p in pages],
    }
    storage.put(storage.buckets.derived, artifact_key, json.dumps(artifact).encode(),
                "application/json")
    return OcrOutput(pages=results, engine=engine_name(), artifact_key=artifact_key)


_ENGINE: str | None = None


def engine_name() -> str:
    global _ENGINE
    if _ENGINE is None:
        # The language models are part of the engine: the same build reads differently with them.
        settings = get_settings()
        second = f", second reading {settings.ocr_second_language}" if settings.ocr_second_language else ""
        _ENGINE = f"pdfium-text-layer+{ocr.tesseract_version()} ({settings.ocr_language}{second})"
    return _ENGINE


def complete(session: Session, ticket: StageTicket, output: OcrOutput) -> bool:
    return processing.complete_ocr(session, CeleryDispatcher(), ticket, output)


# Time limits are enforced only by the prefork pool (see workers/start-prefork.sh): the soft
# limit raises SoftTimeLimitExceeded inside run_stage (retryable), the hard limit kills
# the child process, and the lease then lapses so the reconciler retries the stage.
@celery.task(
    name=TASK_OCR,
    soft_time_limit=get_settings().ocr_task_timeout_seconds,
    time_limit=get_settings().ocr_task_timeout_seconds + TASK_KILL_GRACE_SECONDS,
)
def run_ocr(run_id: str) -> str:
    return run_stage(run_id, "ocr", TASK_OCR, extract_text, complete, SERVICE)

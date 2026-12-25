"""OCR worker: text and layout extraction for one processing run."""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.core import metrics
from app.core.config import get_settings
from app.core.storage import get_storage, ocr_artifact_key, page_image_key
from app.documents.models import Document
from app.workflows import processing
from app.workflows.contracts import OcrOutput, PageResult
from app.workflows.processing import StageTicket
from ml.extraction import readings
from ml.preprocessing import ocr
from workers.common import PermanentError, new_session, stage_job

log = logging.getLogger("aurora.worker.ocr")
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
        max_pixels=settings.max_image_pixels,
        total_timeout=max(1.0, settings.ocr_task_timeout_seconds - 15.0),
        max_pages=settings.max_pdf_pages,
        check_text_layers=settings.ocr_check_text_layers,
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
        if page.picture is not None:
            failed = page.picture.error is not None
            metrics.OCR_TEXT_LAYER_CHECKS.labels(outcome="failed" if failed else "read").inc()
            if failed:
                log.warning("the picture of a page with its own text couldn't be read; its values go "
                            "to review", extra={"run_id": run_id, "page": page.page_number,
                                                "error": page.picture.error})
        results.append(
            PageResult(
                page_number=page.page_number,
                text=page.text,
                method=page.method,
                ocr_confidence=page.confidence,
                width=page.width,
                height=page.height,
                image_key=image_key,
                lost_marks=readings.lost_marks(page.text, [t.text for t in page.second.tokens]) or None
                if page.second is not None else None,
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
    return processing.complete_ocr(session, ticket, output)


# Run by workers/runner.py: the soft limit raises StageTimeLimit inside run_stage (retryable),
# the hard limit kills the child process, and the lease then lapses so the reconciler puts the
# stage back in the queue.
JOB = stage_job("ocr", SERVICE, extract_text, complete,
                soft_limit=get_settings().ocr_task_timeout_seconds,
                processes=get_settings().ocr_concurrency)

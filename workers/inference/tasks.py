"""Inference worker: classification + field extraction for one processing run."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.storage import get_storage
from app.mlops import service as registry
from app.workflows import processing
from app.workflows.contracts import InferenceOutput
from app.workflows.models import DocumentPage
from app.workflows.processing import StageTicket
from workers.common import PermanentError, new_session, stage_job
from workers.inference.engine import ModelCache, ModelUnavailable, infer

SERVICE = "aurora-worker-inference"
MODELS = ModelCache()


def predict(ticket: StageTicket) -> InferenceOutput:
    storage = get_storage()
    session = new_session()
    try:
        production = registry.get_production(session)
        if production is None:
            raise ModelUnavailable("no production model is registered")
        session.expunge(production)
        rows = session.execute(
            select(DocumentPage.page_number, DocumentPage.text, DocumentPage.ocr_confidence)
            .where(DocumentPage.run_id == ticket.run_id)
            .order_by(DocumentPage.page_number)
        ).all()
    finally:
        session.close()
    if not rows:
        raise PermanentError("no OCR pages available for this run")
    model = MODELS.get(production, storage)
    return infer(model, [tuple(r) for r in rows], storage, str(ticket.document_id),
                 str(ticket.run_id))


def complete(session: Session, ticket: StageTicket, output: InferenceOutput) -> bool:
    return processing.complete_inference(session, get_settings(), ticket, output)


# Run by workers/runner.py, under time limits as the OCR (workers/ocr/tasks.py). Each child
# process keeps its own copy of the model (MODELS), loaded on its first stage.
JOB = stage_job("inference", SERVICE, predict, complete,
                soft_limit=get_settings().inference_timeout_seconds,
                processes=get_settings().inference_concurrency)

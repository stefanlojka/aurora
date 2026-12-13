"""Drive pipeline stages in-process, exactly as the workers do, without a broker."""

from __future__ import annotations

import uuid
from pathlib import Path

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.workflows import processing
from workers.inference import tasks as inference_tasks
from workers.ocr import tasks as ocr_tasks

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def sample(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


def run_ocr(run_id, dispatcher):
    with get_session_factory()() as s:
        ticket = processing.begin_stage(s, uuid.UUID(str(run_id)), "ocr", get_settings())
    if ticket is None:
        return None
    output = ocr_tasks.extract_text(ticket)
    with get_session_factory()() as s:
        assert processing.complete_ocr(s, dispatcher, ticket, output)
    return ticket


def run_inference(run_id):
    with get_session_factory()() as s:
        ticket = processing.begin_stage(s, uuid.UUID(str(run_id)), "inference", get_settings())
    if ticket is None:
        return None
    output = inference_tasks.predict(ticket)
    with get_session_factory()() as s:
        assert processing.complete_inference(s, get_settings(), ticket, output)
    return ticket


def process(run_id, dispatcher) -> None:
    assert run_ocr(run_id, dispatcher) is not None
    assert run_inference(run_id) is not None


def upload(client, headers, name: str, access_group: str | None = "finance", data: bytes | None = None):
    form = {"access_group": access_group} if access_group else {}
    return client.post("/api/v1/documents", headers=headers, data=form,
                       files={"file": (name, data if data is not None else sample(name))})

"""Drive pipeline stages in-process, exactly as the workers do, without a broker."""

from __future__ import annotations

import secrets
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import db_roles
from app.core.config import get_settings
from app.core.db import get_engine, get_session_factory
from app.workflows import processing
from workers.inference import tasks as inference_tasks
from workers.ocr import tasks as ocr_tasks

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


@contextmanager
def connected_as(database: str, role: str, grants: db_roles.Grants):
    """A session factory connected as `role` with exactly `grants`."""
    password = secrets.token_urlsafe(24)
    with get_engine().begin() as conn:
        db_roles.ensure_role(conn, role, password, grants)
    parts = urlsplit(database)
    netloc = f"{role}:{password}@{parts.hostname}" + (f":{parts.port}" if parts.port else "")
    engine = create_engine(urlunsplit(parts._replace(netloc=netloc)))
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    finally:
        engine.dispose()


def sample(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


def scanned_certificate(patient: str) -> bytes:
    """A synthetic medical certificate, scanned: a PNG with no text layer."""
    import io

    from PIL import Image, ImageDraw, ImageFont

    from ml.evaluation.ocr_eval import font_path

    font = ImageFont.truetype(str(font_path()), 30)
    lines = ["Lakeside Health Centre", "MEDICAL CERTIFICATE", "", f"Patient: {patient}",
             "Date of issue: 2026-03-02", "",
             "I certify that the patient has been examined and is unfit for work",
             "from 2026-03-02 to 2026-03-20.", "", "Physician: Dr. Anna Berg"]
    page = Image.new("L", (1700, 2200), 255)
    draw = ImageDraw.Draw(page)
    for n, line in enumerate(lines):
        draw.text((150, 150 + 60 * n), line, font=font, fill=20)
    out = io.BytesIO()
    page.save(out, "PNG")
    return out.getvalue()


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

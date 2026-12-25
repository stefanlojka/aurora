"""Upload -> OCR -> inference, and the reliability mechanisms around it."""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import func, select, update

from app.audit.models import AuditEvent
from app.core.config import Settings, get_settings
from app.core.db import utcnow
from app.core.storage import ocr_artifact_key
from app.documents.models import Document
from app.workflows import processing
from app.workflows.models import (
    ApprovedResult,
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    StageExecution,
)
from tests.integration.helpers import process, run_inference, run_ocr, sample, scanned_certificate, upload
from workers.inference import tasks as inference_tasks
from workers.ocr import tasks as ocr_tasks

pytestmark = pytest.mark.integration


def _status(session, doc_id) -> str:
    session.expire_all()
    return session.get(Document, uuid.UUID(doc_id)).status


def _stage(session, run_id, stage) -> StageExecution:
    session.expire_all()
    return session.scalar(select(StageExecution).where(
        StageExecution.run_id == uuid.UUID(str(run_id)), StageExecution.stage == stage))


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


def test_upload_stores_original_and_queues_its_ocr(client, auth, session, storage):
    r = upload(client, auth("finance"), "invoice-digital.pdf")
    assert r.status_code == 202, r.text
    body = r.json()
    doc = session.get(Document, uuid.UUID(body["document"]["id"]))
    assert doc.status == "QUEUED" and doc.access_group == "finance"
    assert storage.get(storage.buckets.originals, doc.storage_key) == sample("invoice-digital.pdf")
    assert _stage(session, body["run_id"], "ocr").available_at is not None
    assert body["status_url"].endswith(body["document"]["id"])


def test_duplicate_upload_returns_existing_document(client, auth):
    first = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    r = upload(client, auth("finance"), "invoice-digital.pdf")
    assert r.status_code == 409
    assert r.json()["details"]["existing_document_id"] == first
    # The same bytes in a different access group are a different document.
    assert upload(client, auth("reviewer"), "invoice-digital.pdf", access_group="social-services").status_code == 202


@pytest.mark.parametrize(("name", "status"), [
    ("invalid/corrupt.pdf", 422), ("invalid/encrypted.pdf", 415),
    ("invalid/notes.txt", 415), ("invalid/renamed-text.pdf", 415),
])
def test_invalid_uploads_are_rejected_and_audited(client, auth, session, name, status):
    r = upload(client, auth("finance"), name)
    assert r.status_code == status, r.text
    assert session.scalar(select(Document)) is None
    assert session.scalar(select(StageExecution)) is None
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "document.upload"))
    assert event.outcome == "rejected"


# ---------------------------------------------------------------------------
# Processing
# ---------------------------------------------------------------------------


def test_born_digital_invoice_is_processed_end_to_end(client, auth, session, production_model):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    doc_id, run_id = r["document"]["id"], r["run_id"]
    process(run_id)

    # Governance default: a human approves every result, even confident ones.
    assert _status(session, doc_id) == "IN_REVIEW"
    pred = session.scalar(select(ClassificationPrediction).where(
        ClassificationPrediction.run_id == uuid.UUID(run_id)))
    assert pred.label == "invoice"
    assert pred.model_version == production_model.version
    assert pred.model_version_id == production_model.id

    fields = {f.name: f for f in session.scalars(select(ExtractedField).where(
        ExtractedField.run_id == uuid.UUID(run_id)))}
    total = fields["total_amount"]
    assert total.value is not None and total.page_number == 1
    assert total.bboxes, "text-layer extraction must provide word boxes for highlighting"
    page = session.scalar(select(DocumentPage).where(DocumentPage.run_id == uuid.UUID(run_id)))
    assert page.method == "text_layer"
    assert total.raw_value.split()[0] in page.text[total.span_start:total.span_end + 5]

    results = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("reader")).json()
    assert results["prediction"]["label"] == "invoice"
    history = client.get(f"/api/v1/documents/{doc_id}/history", headers=auth("reader")).json()
    actions = [e["action"] for e in history["events"]]
    for expected in ("document.upload", "ocr.completed", "prediction.recorded", "routing.decided"):
        assert expected in actions


def test_audit_events_of_a_run_are_written_in_order(client, auth, session, production_model):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    process(r["run_id"])
    events = session.scalars(select(AuditEvent).where(
        AuditEvent.resource_id == r["document"]["id"]).order_by(AuditEvent.id)).all()
    shown = [e.details["to"] if e.action == "document.status_changed" else e.action for e in events]
    assert shown == [
        "document.upload", "QUEUED",
        "OCR_RUNNING", "OCR_COMPLETED", "ocr.completed",
        "INFERENCE_RUNNING", "prediction.recorded", "validation.completed", "routing.decided",
        "IN_REVIEW",
    ]


def test_a_documents_stages_are_listed_in_the_order_they_run(client, auth, session, production_model):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    process(r["run_id"])
    # Changing the OCR row last stores it after the inference: unsorted, the database then returns it second.
    session.execute(update(StageExecution).where(
        StageExecution.run_id == uuid.UUID(r["run_id"]), StageExecution.stage == "ocr").values(attempts=1))
    session.commit()
    doc_id = r["document"]["id"]
    detail = client.get(f"/api/v1/documents/{doc_id}", headers=auth("finance")).json()
    assert [s["stage"] for s in detail["stages"]] == ["ocr", "inference"]
    history = client.get(f"/api/v1/documents/{doc_id}/history", headers=auth("finance")).json()
    assert [s["stage"] for s in history["stages"][r["run_id"]]] == ["ocr", "inference"]


@pytest.mark.ocr
def test_scanned_image_goes_through_tesseract(client, auth, session, production_model, storage):
    r = upload(client, auth("reviewer"), "medical-certificate-scan.pdf", access_group="social-services").json()
    process(r["run_id"])
    page = session.scalar(select(DocumentPage).where(DocumentPage.run_id == uuid.UUID(r["run_id"])))
    assert page.method == "ocr" and page.ocr_confidence is not None
    assert storage.exists(storage.buckets.derived, page.image_key)
    img = client.get(f"/api/v1/documents/{r['document']['id']}/pages/1/image", headers=auth("reviewer"))
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"


@pytest.mark.ocr
def test_a_name_a_second_reading_reads_differently_is_flagged(
    client, auth, session, production_model, storage
):
    """English and Swedish data read "Öberg" as "Oberg"; Swedish data alone reads it right."""
    r = upload(client, auth("reviewer"), "certificate.png", access_group="social-services",
               data=scanned_certificate("Tomas Öberg")).json()
    process(r["run_id"])
    artifact = json.loads(storage.get(storage.buckets.derived,
                                      ocr_artifact_key(r["document"]["id"], r["run_id"])))
    assert artifact["engine"].endswith(", second reading swe)")
    assert "Öberg" in [t["t"] for t in artifact["pages"][0]["second"]["tokens"]]
    patient = session.scalar(select(ExtractedField).where(
        ExtractedField.run_id == uuid.UUID(r["run_id"]), ExtractedField.name == "patient_name"))
    assert patient.value == "Tomas Oberg"
    assert {"code": "extraction_uncertain",
            "message": 'A second reading of the page has "Tomas Öberg" here; check the name against the '
                       "page"} in patient.review_reasons
    assert _status(session, r["document"]["id"]) == "IN_REVIEW"
    # Kept with the page's text too, for a warning about a suggested name (ADR 0018).
    page = session.scalar(select(DocumentPage).where(DocumentPage.run_id == uuid.UUID(r["run_id"])))
    assert page.lost_marks["oberg"] == "öberg"


def _scanned_invoice(shown: str, stored: str) -> bytes:
    """A scan whose picture shows one IBAN while the text that came with it says another."""
    import pypdfium2 as pdfium
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    def page(iban: str, picture=None) -> bytes:
        out = io.BytesIO()
        c = canvas.Canvas(out, pagesize=(595, 842), invariant=True)
        if picture is not None:
            c.drawImage(ImageReader(picture), 0, 0, 595, 842)
        text = c.beginText(60, 760)
        text.setFont("Helvetica", 14)
        text.setTextRenderMode(0 if picture is None else 3)
        for line in ("INVOICE", "Vendor: Nordvik Bygg AB", "Invoice number: INV-2026-0417",
                     "Invoice date: 2026-03-14", "Total amount: 1200.00 EUR", f"IBAN: {iban}"):
            text.textLine(line)
            text.moveCursor(0, 14)
        c.drawText(text)
        c.save()
        return out.getvalue()

    printed = pdfium.PdfDocument(page(shown))
    return page(stored, printed[0].render(scale=200 / 72).to_pil())


@pytest.mark.ocr
@pytest.mark.parametrize("check", [True, False])
def test_a_value_the_picture_of_a_scan_does_not_show_goes_to_review(
    client, auth, session, production_model, storage, monkeypatch, check
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ocr_check_text_layers", check)
    shown, stored = "DE89370400440532013000", "GB29NWBK60161331926819"
    r = upload(client, auth("reviewer"), "scan.pdf", data=_scanned_invoice(shown, stored)).json()
    process(r["run_id"])
    page = session.scalar(select(DocumentPage).where(DocumentPage.run_id == uuid.UUID(r["run_id"])))
    assert page.method == "text_layer" and stored in page.text  # the file's own text stays
    artifact = json.loads(storage.get(storage.buckets.derived,
                                      ocr_artifact_key(r["document"]["id"], r["run_id"])))
    assert ("picture" in artifact["pages"][0]) is check
    fields = {f.name: f for f in session.scalars(select(ExtractedField).where(
        ExtractedField.run_id == uuid.UUID(r["run_id"])))}
    warned = {name for name, f in fields.items()
              if any("text stored in the file" in reason["message"] for reason in f.review_reasons or [])}
    assert warned == ({"iban"} if check else set())
    if check:
        # Another Tesseract version may misread a character of it; the wording has its own test.
        messages = [reason["message"] for reason in fields["iban"].review_reasons]
        assert not any(stored in m for m in messages), messages
        assert _status(session, r["document"]["id"]) == "IN_REVIEW"


@pytest.mark.ocr
def test_a_second_reading_that_times_out_leaves_the_document_as_it_was(
    client, auth, session, production_model, storage, monkeypatch
):
    from ml.preprocessing import ocr

    tesseract = ocr._tesseract

    def slow_swedish(exe, prepared, *, language, **kwargs):
        if language == "swe":
            raise ocr.OcrError("tesseract timed out after 120s", retryable=True)
        return tesseract(exe, prepared, language=language, **kwargs)

    monkeypatch.setattr(ocr, "_tesseract", slow_swedish)
    r = upload(client, auth("reviewer"), "certificate.png", access_group="social-services",
               data=scanned_certificate("Tomas Öberg")).json()
    process(r["run_id"])
    artifact = json.loads(storage.get(storage.buckets.derived,
                                      ocr_artifact_key(r["document"]["id"], r["run_id"])))
    assert artifact["pages"][0]["second"] == {"language": "swe", "error": "tesseract timed out after 120s"}
    patient = session.scalar(select(ExtractedField).where(
        ExtractedField.run_id == uuid.UUID(r["run_id"]), ExtractedField.name == "patient_name"))
    assert session.scalar(select(DocumentPage.lost_marks)) is None
    assert patient.value == "Tomas Oberg"
    assert not any("second reading" in reason["message"] for reason in patient.review_reasons)
    assert _status(session, r["document"]["id"]) == "IN_REVIEW"


def test_a_text_layer_pdf_is_not_read_twice(client, auth, storage, production_model):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    process(r["run_id"])
    artifact = json.loads(storage.get(storage.buckets.derived,
                                      ocr_artifact_key(r["document"]["id"], r["run_id"])))
    assert [p["method"] for p in artifact["pages"]] == ["text_layer"]
    assert "second" not in artifact["pages"][0]


def test_invalid_iban_routes_to_review_with_reason(client, auth, session, production_model):
    r = upload(client, auth("finance"), "invoice-invalid-iban.pdf").json()
    process(r["run_id"])
    iban = session.scalar(select(ExtractedField).where(
        ExtractedField.run_id == uuid.UUID(r["run_id"]), ExtractedField.name == "iban"))
    assert any(reason["code"] == "validation_error" for reason in iban.review_reasons)


def test_search_respects_document_access(client, auth, production_model):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    process(r["run_id"])
    found = client.post("/api/v1/documents/search", json={"q": "invoice"}, headers=auth("reader")).json()
    hits = found["items"]
    assert found["total"] == 1
    assert [h["document"]["id"] for h in hits] == [r["document"]["id"]]
    assert hits[0]["snippet"]
    empty = client.post("/api/v1/documents/search", json={"q": "invoice"}, headers=auth("social")).json()
    assert empty == {"items": [], "total": 0}


def test_search_pages_cover_every_hit_and_report_the_total(
    client, auth, production_model
):
    for n in range(3):
        r = upload(client, auth("finance"), "invoice-digital.pdf",
                   data=sample("invoice-digital.pdf") + f"\n% {n}".encode()).json()
        process(r["run_id"])

    def page(limit, offset):
        r = client.post("/api/v1/documents/search", json={"q": "invoice", "limit": limit, "offset": offset},
                        headers=auth("reader"))
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 3
        return [(h["document"]["id"], h["page_number"]) for h in body["items"]]

    everything = page(10, 0)
    assert len(everything) == len(set(everything)) == 3
    assert page(2, 0) + page(2, 2) == everything
    assert page(2, 4) == []


@pytest.mark.parametrize("body", [
    {}, {"q": "i"}, {"q": "i" * 201}, {"q": "invoice", "offset": -1}, {"q": "invoice", "limit": 101},
])
def test_search_refuses_bad_requests(client, auth, body):
    assert client.post("/api/v1/documents/search", json=body, headers=auth("reader")).status_code == 422


def test_search_text_is_not_accepted_in_the_address(client, auth):
    """Addresses end up in logs and in the browser's history."""
    r = client.get("/api/v1/documents/search?q=invoice", headers=auth("reader"))
    assert r.status_code == 422 and "items" not in r.json()
    r = client.post("/api/v1/documents/search?q=invoice", headers=auth("reader"))
    assert r.status_code == 422 and "items" not in r.json()


# ---------------------------------------------------------------------------
# Reliability: idempotency, fencing, retries, leases
# ---------------------------------------------------------------------------


def test_duplicate_delivery_is_skipped(client, auth, session, production_model):
    run_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["run_id"]
    process(run_id)
    pages_before = session.scalars(select(DocumentPage)).all()
    # Redelivery of both messages (at-least-once queue): nothing is executed again.
    assert processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings()) is None
    assert processing.begin_stage(session, uuid.UUID(run_id), "inference", get_settings()) is None
    assert len(session.scalars(select(DocumentPage)).all()) == len(pages_before)
    assert _stage(session, run_id, "ocr").attempts == 1


def test_inference_waits_for_ocr(client, auth, session):
    run_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["run_id"]
    assert processing.begin_stage(session, uuid.UUID(run_id), "inference", get_settings()) is None


def test_concurrent_claim_is_prevented_by_lease(client, auth, session):
    run_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["run_id"]
    first = processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings())
    assert first is not None
    assert processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings()) is None


def test_stale_worker_result_is_discarded(client, auth, session):
    """A worker whose lease expired must not overwrite the newer attempt's result."""
    run_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["run_id"]
    stale = processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings())
    session.execute(update(StageExecution).values(locked_until=utcnow() - timedelta(seconds=1)))
    session.commit()
    processing.reconcile(session, get_settings())
    fresh = processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings())
    assert fresh.attempt == stale.attempt + 1

    from workers.ocr.tasks import extract_text
    output = extract_text(stale)
    assert processing.complete_ocr(session, stale, output) is False  # fenced
    assert processing.complete_ocr(session, fresh, output) is True


def _take_over(session, run_id, stage):
    """One worker loses its lease and another takes the stage. Returns both tickets."""
    stale = processing.begin_stage(session, uuid.UUID(run_id), stage, get_settings())
    _expire_lease(session, run_id, stage)
    processing.reconcile(session, get_settings())
    return stale, processing.begin_stage(session, uuid.UUID(run_id), stage, get_settings())


def _expire_lease(session, run_id, stage) -> None:
    _stage(session, run_id, stage).locked_until = utcnow() - timedelta(seconds=1)
    session.commit()


def test_stale_inference_result_is_discarded(client, auth, session, production_model):
    from workers.inference.tasks import predict

    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    assert run_ocr(r["run_id"]) is not None
    stale, fresh = _take_over(session, r["run_id"], "inference")
    output = predict(stale)
    assert processing.complete_inference(session, get_settings(), stale, output) is False
    assert session.scalar(select(ClassificationPrediction)) is None
    assert session.scalar(select(ExtractedField)) is None
    assert _status(session, r["document"]["id"]) == "INFERENCE_RUNNING"

    assert processing.complete_inference(session, get_settings(), fresh, output) is True
    assert len(session.scalars(select(ClassificationPrediction)).all()) == 1
    assert _status(session, r["document"]["id"]) == "IN_REVIEW"


def test_stale_failure_report_is_discarded(client, auth, session):
    """A worker that lost its lease can't fail the attempt that replaced it."""
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    stale, fresh = _take_over(session, r["run_id"], "ocr")
    for retryable in (True, False):
        assert processing.fail_stage(session, stale, "late error", retryable=retryable) is None
    stage = _stage(session, r["run_id"], "ocr")
    assert (stage.status, stage.attempts, stage.last_error) == ("running", fresh.attempt, None)
    assert _status(session, r["document"]["id"]) == "OCR_RUNNING"


def test_a_crash_on_the_last_attempt_fails_the_document(client, auth, session):
    """The message is delivered again before the reconciler has seen the expired lease."""
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    run_id = uuid.UUID(r["run_id"])
    for _ in range(get_settings().stage_max_attempts):
        assert processing.begin_stage(session, run_id, "ocr", get_settings()) is not None
        _expire_lease(session, run_id, "ocr")
    assert processing.begin_stage(session, run_id, "ocr", get_settings()) is None
    assert _status(session, r["document"]["id"]) == "FAILED"
    run = session.get(ProcessingRun, run_id)
    assert run.status == "failed" and "lease expired after final attempt" in run.error
    assert _stage(session, run_id, "ocr").locked_until is None


def test_a_message_for_a_deleted_document_is_skipped(client, auth, session):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    doc_id = r["document"]["id"]
    deleted = client.post(f"/api/v1/documents/{doc_id}/delete", headers=auth("admin"),
                          json={"reason": "test"})
    assert deleted.status_code < 300, deleted.text
    assert processing.begin_stage(session, uuid.UUID(r["run_id"]), "ocr", get_settings()) is None
    stage = _stage(session, r["run_id"], "ocr")
    assert (stage.status, stage.attempts) == ("pending", 0)
    assert processing.begin_stage(session, uuid.uuid4(), "ocr", get_settings()) is None  # unknown run


@pytest.mark.parametrize("stage", ["ocr", "inference"])
@pytest.mark.parametrize("outcome", ["result", "failure"])
def test_a_document_deleted_during_a_stage_gets_nothing_back(
        client, auth, production_model, session, monkeypatch, stage, outcome):
    """A worker finishes after the deletion: its text and values must not be stored again."""
    monkeypatch.setenv("AURORA_AUTO_APPROVE_STRAIGHT_THROUGH", "true")
    settings = Settings(profile="test")
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    doc_id, run_id = r["document"]["id"], r["run_id"]
    if stage == "inference":
        run_ocr(run_id)
    ticket = processing.begin_stage(session, uuid.UUID(run_id), stage, settings)
    output = (ocr_tasks.extract_text if stage == "ocr" else inference_tasks.predict)(ticket)
    r = client.post(f"/api/v1/documents/{doc_id}/delete", headers=auth("admin"), json={"reason": "test"})
    assert r.status_code < 300, r.text
    session.expire_all()
    status = session.get(Document, uuid.UUID(doc_id)).status
    session.rollback()

    if outcome == "failure":
        assert processing.fail_stage(session, ticket, "storage timeout", retryable=True) is None
    elif stage == "ocr":
        assert not processing.complete_ocr(session, ticket, output)
    else:
        assert not processing.complete_inference(session, settings, ticket, output)
    assert _status(session, doc_id) == status
    for model in (DocumentPage, ClassificationPrediction, ExtractedField, ApprovedResult):
        assert session.scalar(select(func.count()).select_from(model)) == 0, model.__name__
    queued = select(func.count()).select_from(StageExecution).where(StageExecution.available_at.is_not(None))
    assert session.scalar(queued) == 0  # no retry and no next stage
    assert session.scalar(select(AuditEvent.action).order_by(AuditEvent.id.desc())) == "document.deleted"


def test_retryable_failures_back_off_then_dead_letter(client, auth, session):
    doc_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    run_id = session.get(Document, uuid.UUID(doc_id)).current_run_id
    delays = []
    for _ in range(3):
        ticket = processing.begin_stage(session, run_id, "ocr", get_settings())
        assert ticket is not None
        delays.append(processing.fail_stage(session, ticket, "storage timeout", retryable=True))
    assert delays == [5.0, 10.0, None]
    assert _status(session, doc_id) == "FAILED"
    run = session.get(ProcessingRun, run_id)
    assert run.status == "failed" and "storage timeout" in run.error
    assert processing.begin_stage(session, run_id, "ocr", get_settings()) is None


def test_failed_runs_are_visible_to_admins_and_reprocessable(client, auth, session):
    doc_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["document"]["id"]
    run_id = session.get(Document, uuid.UUID(doc_id)).current_run_id
    processing.fail_stage(session, processing.begin_stage(session, run_id, "ocr", get_settings()),
                        "boom", retryable=False)
    failed = client.get("/api/v1/admin/failed-runs", headers=auth("admin")).json()
    assert [f["document"]["id"] for f in failed] == [doc_id]
    r = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("finance"))
    assert r.status_code == 202
    assert _status(session, doc_id) == "QUEUED"
    assert session.get(ProcessingRun, run_id).status == "failed"  # history is kept


def test_a_document_being_processed_cannot_be_reprocessed(client, auth, session, production_model):
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    process(r["run_id"])
    new_run = client.post(f"/api/v1/documents/{r['document']['id']}/reprocess",
                          headers=auth("finance")).json()["id"]
    newer = client.post(f"/api/v1/documents/{r['document']['id']}/reprocess", headers=auth("finance"))
    assert newer.status_code == 409  # QUEUED documents are already being reprocessed
    assert run_ocr(new_run) is not None
    runs = session.scalars(select(ProcessingRun).order_by(ProcessingRun.run_number)).all()
    assert [run.run_number for run in runs] == [1, 2]


def test_lease_renewal_is_fenced(client, auth, session):
    run_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["run_id"]
    first = processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings())
    session.execute(update(StageExecution).values(locked_until=utcnow() + timedelta(seconds=5)))
    session.commit()
    assert processing.renew_lease(session, first, get_settings())
    assert _stage(session, run_id, "ocr").locked_until > utcnow() + timedelta(seconds=60)
    # Once the lease expired and another attempt took over, the old worker cannot renew.
    session.execute(update(StageExecution).values(locked_until=utcnow() - timedelta(seconds=1)))
    session.commit()
    processing.reconcile(session, get_settings())
    second = processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings())
    assert not processing.renew_lease(session, first, get_settings())
    assert processing.renew_lease(session, second, get_settings())


def test_worker_records_failure_and_schedules_retry(client, auth, session, monkeypatch):
    """Exercise the worker wrapper itself (not just the processing service)."""
    from workers import common

    run_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["run_id"]

    def boom(_ticket):
        raise common.RetryableError("object storage timeout")

    def take():
        return processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings())

    before = utcnow()
    assert common.run_stage(take(), boom, lambda *_: True, "test") == "retry_scheduled"
    stage = _stage(session, run_id, "ocr")
    assert stage.status == "pending" and "object storage timeout" in stage.last_error
    assert stage.available_at >= before + timedelta(seconds=5)  # back in the queue, after the backoff

    def bad_input(_ticket):
        raise common.PermanentError("no text")

    assert common.run_stage(take(), bad_input, lambda *_: True, "test") == "failed"
    assert _status(session, session.scalar(select(ProcessingRun.document_id).where(
        ProcessingRun.id == uuid.UUID(run_id))).hex) == "FAILED"


def test_lease_renewer_stops_at_max_runtime(client, auth, session, monkeypatch):
    """A hung attempt must not keep its lease forever (thread pools cannot kill it)."""
    from workers import common

    run_id = upload(client, auth("finance"), "invoice-digital.pdf").json()["run_id"]
    ticket = processing.begin_stage(session, uuid.UUID(run_id), "ocr", get_settings())
    renewals = []
    monkeypatch.setattr(processing, "renew_lease", lambda *a: renewals.append(1) or True)
    renewer = common.LeaseRenewer(ticket, interval_s=0.01, max_runtime_s=0.05)
    renewer.start()
    renewer.join(timeout=2)
    assert not renewer.is_alive()
    assert 1 <= len(renewals) <= 6


def test_overview_counts_processed_documents(client, auth, production_model):
    """With data in it: grouping by the routing decision once failed on PostgreSQL."""
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    process(r["run_id"])
    response = client.get("/api/v1/overview", headers=auth("reviewer"))
    assert response.status_code == 200
    routing = response.json()["routing"]
    assert sum(routing.values()) == 1 and set(routing) <= {"straight_through", "review_required"}


@pytest.mark.parametrize(("setting", "printed", "read_as", "flagged", "settled"), [
    ("unknown", "", "2026-04-03", True, []),
    ("day-first", "", "2026-04-03", False, ["letter_date"]),
    # The document shows both orders: the setting doesn't apply to it.
    ("day-first", "Valid from 30/09/2026 to 10/29/2026", "2026-04-03", True, []),
    # It shows month first only: its dates are read that way, whatever the setting says.
    ("day-first", "Printed 10/29/2026", "2026-03-04", False, []),
])
def test_the_operators_date_order_settles_unclear_dates(
        client, auth, production_model, session, monkeypatch,
        setting, printed, read_as, flagged, settled):
    monkeypatch.setattr(get_settings(), "date_order", setting)
    pdf = io.BytesIO()
    page = canvas.Canvas(pdf)
    lines = ("From: Lakeside County", "To: Nora Wikström", "Date: 03/04/2026", "Subject: Your request",
             "Dear Nora Wikström,", "Thank you for your letter. We have received your request and will",
             "answer it as soon as possible.", printed, "Kind regards,", "Lakeside County")
    for i, line in enumerate(lines):
        page.drawString(60, 780 - 22 * i, line)
    page.save()
    r = upload(client, auth("social"), "letter.pdf", "social-services", pdf.getvalue())
    assert r.status_code == 202, r.text
    doc_id, run_id = r.json()["document"]["id"], r.json()["run_id"]
    process(run_id)

    results = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("social")).json()
    field = next(f for f in results["fields"] if f["name"] == "letter_date")
    assert field["value"] == read_as
    assert any("month-first" in r["message"] for r in field["review_reasons"]) is flagged
    run = session.get(ProcessingRun, uuid.UUID(run_id))
    assert run.routing["dates_settled_by_setting"] == settled
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "routing.decided"))
    assert event.details["dates_settled_by_setting"] == settled
    assert client.get("/api/v1/admin/config", headers=auth("admin")).json()["date_order"] == setting


@pytest.mark.parametrize(("uploaded", "printed", "flagged"), [
    (datetime(2026, 2, 11, tzinfo=UTC), "", False),  # month first, it would be from 2 September
    (datetime(2026, 11, 11, tzinfo=UTC), "", True),
    (datetime(2026, 2, 11, tzinfo=UTC), "Valid from 30/09/2025 to 10/29/2025", True),  # it shows both orders
])
def test_a_date_that_can_only_be_day_first_needs_no_review(
        client, auth, production_model, session, uploaded, printed, flagged):
    pdf = io.BytesIO()
    page = canvas.Canvas(pdf)
    lines = ("From: Lakeside County", "To: Nora Wikström", "Date: 09/02/2026", "Subject: Your request",
             "Dear Nora Wikström,", "Thank you for your letter. We have received your request and will",
             "answer it as soon as possible.", printed, "Kind regards,", "Lakeside County")
    for i, line in enumerate(lines):
        page.drawString(60, 780 - 22 * i, line)
    page.save()
    r = upload(client, auth("social"), "letter.pdf", "social-services", pdf.getvalue())
    assert r.status_code == 202, r.text
    doc_id, run_id = r.json()["document"]["id"], r.json()["run_id"]
    session.get(Document, uuid.UUID(doc_id)).created_at = uploaded
    session.commit()
    process(run_id)

    results = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("social")).json()
    field = next(f for f in results["fields"] if f["name"] == "letter_date")
    assert field["value"] == "2026-02-09"
    assert any("month-first" in r["message"] for r in field["review_reasons"]) is flagged
    settled = [] if flagged else ["letter_date"]
    session.expire_all()
    assert session.get(ProcessingRun, uuid.UUID(run_id)).routing["dates_settled_by_elimination"] == settled
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "routing.decided"))
    assert event.details["dates_settled_by_elimination"] == settled


@pytest.mark.parametrize(("due", "settled"), [
    ("08/04/2024", True),  # 30 days day first; month first 4 August, 148 days
    ("09/04/2024", False),  # 31 days is no usual term
])
def test_an_invoice_due_after_a_usual_term_needs_no_review_of_its_date(
        client, auth, production_model, session, due, settled):
    pdf = io.BytesIO()
    page = canvas.Canvas(pdf)
    lines = ("Supplier: Nordvik Facility Services GmbH",
             "Bill to: Regional Social Insurance Office (Demo), Parkgatan 66, 211 70 Västerholm",
             "Invoice No. F9504083", "Date: 2024-03-09", f"Payment due: {due}",
             "Services rendered during February according to framework agreement.",
             "Amount to pay: SEK 51686.00",
             "Thank you for your business. Questions about this invoice can be sent to our accounts team.")
    for i, line in enumerate(lines):
        page.drawString(40, 780 - 22 * i, line)
    page.save()
    r = upload(client, auth("finance"), "invoice.pdf", "finance", pdf.getvalue())
    assert r.status_code == 202, r.text
    doc_id, run_id = r.json()["document"]["id"], r.json()["run_id"]
    session.get(Document, uuid.UUID(doc_id)).created_at = datetime(2024, 3, 12, tzinfo=UTC)
    session.commit()
    process(run_id)

    results = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("finance")).json()
    assert results["prediction"]["label"] == "invoice"
    field = next(f for f in results["fields"] if f["name"] == "due_date")
    assert any("month-first" in r["message"] for r in field["review_reasons"]) is not settled
    expected = ["due_date"] if settled else []
    session.expire_all()
    routing = session.get(ProcessingRun, uuid.UUID(run_id)).routing
    assert routing["dates_settled_by_usual_terms"] == expected
    assert routing["dates_settled_by_terms"] == routing["dates_settled_by_elimination"] == []
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "routing.decided"))
    assert event.details["dates_settled_by_usual_terms"] == expected


def test_a_number_and_a_name_that_look_misread_are_questioned_but_can_be_approved(
        client, auth, production_model):
    pdf = io.BytesIO()
    page = canvas.Canvas(pdf)
    lines = ("From: Regiona1 Social Insurance Office", "To: Nora Wikström", "Date: 2026-02-19",
             "Our reference: REF/2O26/25032", "Subject: Your request", "Dear Nora Wikström,",
             "Thank you for your letter. We have received your request and will", "answer it as soon as possible.",
             "Kind regards,", "Regiona1 Social Insurance Office")
    for i, line in enumerate(lines):
        page.drawString(60, 780 - 22 * i, line)
    page.save()
    r = upload(client, auth("social"), "letter.pdf", "social-services", pdf.getvalue())
    assert r.status_code == 202, r.text
    doc_id = r.json()["document"]["id"]
    process(r.json()["run_id"])

    results = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("social")).json()
    fields = {f["name"]: f for f in results["fields"]}
    for name, value, problem in (
            ("reference_number", "REF/2O26/25032", "a letter where a digit is more likely"),
            ("sender", "Regiona1 Social Insurance Office", "a digit where a letter is more likely")):
        assert fields[name]["value"] == value
        assert any(reason["code"] == "validation_warning" and problem in reason["message"]
                   for reason in fields[name]["review_reasons"])
    approve = f"/api/v1/documents/{doc_id}/review/approve"
    assert client.post(approve, headers=auth("social"), json={}).status_code == 409

    # One is corrected. The other is really printed like that, so the person confirms it.
    for field in fields.values():
        if field["review_reasons"]:
            decision = ({"action": "correct", "value": "REF/2026/25032"} if field["name"] == "reference_number"
                        else {"action": "confirm"})
            r = client.post(f"/api/v1/documents/{doc_id}/review/fields/{field['id']}", headers=auth("social"),
                            json=decision)
            assert r.status_code == 200, r.text
    r = client.post(approve, headers=auth("social"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["fields"]["reference_number"] == "REF/2026/25032"
    assert r.json()["fields"]["sender"] == "Regiona1 Social Insurance Office"


def test_reprocessing_forgets_the_type_of_the_earlier_run(client, auth, production_model, session):
    r = upload(client, auth("admin"), "invoice-digital.pdf").json()
    doc_id, predicted = r["document"]["id"], "invoice"
    process(r["run_id"])
    r = client.post(f"/api/v1/documents/{doc_id}/review/classification", headers=auth("admin"),
                    json={"document_type": "correspondence"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("admin"))
    process(r.json()["id"])
    session.expire_all()
    assert session.get(Document, uuid.UUID(doc_id)).document_type is None
    # The reviewer can choose it again: the new run's type is the predicted one.
    r = client.post(f"/api/v1/documents/{doc_id}/review/classification", headers=auth("admin"),
                    json={"document_type": predicted})
    assert r.status_code == 422
    r = client.post(f"/api/v1/documents/{doc_id}/review/classification", headers=auth("admin"),
                    json={"document_type": "correspondence"})
    assert r.status_code == 200, r.text


def test_a_file_over_the_limit_is_counted_and_audited(client, auth, session):
    from app.core import metrics

    rejected = metrics.UPLOADS_REJECTED.labels(reason="too_large")._value
    before = rejected.get()
    r = upload(client, auth("finance"), "invoice-digital.pdf",
               data=b"%PDF-" + b"x" * get_settings().max_upload_bytes)
    assert (r.status_code, r.json()["error"]) == (413, "file_too_large")
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "document.upload"))
    assert (event.outcome, event.details["reason"]) == ("rejected", "too_large")
    assert rejected.get() == before + 1
    # As large as the limit is fine: this one is refused for its content.
    r = upload(client, auth("finance"), "invoice-digital.pdf",
               data=b"%PDF-" + b"x" * (get_settings().max_upload_bytes - 5))
    assert (r.status_code, r.json()["details"]["reason"]) == (422, "malformed_pdf")


def test_a_document_whose_ocr_details_are_lost_goes_to_a_person(
    client, auth, session, production_model, storage, monkeypatch
):
    """Its misread words aren't marked, so it must not be approved by itself."""
    monkeypatch.setattr(get_settings(), "auto_approve_straight_through", True)
    body = upload(client, auth("finance"), "invoice-digital.pdf").json()
    doc_id, run_id = body["document"]["id"], body["run_id"]
    run_ocr(run_id)
    storage.put(storage.buckets.derived, ocr_artifact_key(doc_id, run_id), b"[1]")
    run_inference(run_id)
    detail = client.get(f"/api/v1/documents/{doc_id}", headers=auth("finance")).json()
    assert detail["document"]["status"] == "IN_REVIEW"
    assert "ocr_checks_skipped" in [r["code"] for r in detail["run"]["routing"]["document_reasons"]]

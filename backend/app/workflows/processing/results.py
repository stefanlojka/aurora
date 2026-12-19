"""Store what the OCR and inference workers found, and route the document."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import SYSTEM
from app.core import metrics
from app.core.config import Settings
from app.core.db import utcnow
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.workflows import review, states, validation
from app.workflows.contracts import ClassificationOutput, InferenceOutput, OcrOutput
from app.workflows.models import (
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    StageExecution,
    ValidationResult,
)
from app.workflows.processing.routing import (
    VENDOR_UNLABELLED,
    Routing,
    day_first_fits,
    day_first_fits_usual_terms,
    day_first_is_certain,
    route,
)
from app.workflows.processing.stages import StageTicket, enqueue, fenced_stage, finish_stage
from app.workflows.schemas import fields_for


def complete_ocr(session: Session, ticket: StageTicket, output: OcrOutput) -> bool:
    row = fenced_stage(session, ticket, also_lock="inference")
    if row is None:
        return False
    document = session.get(Document, ticket.document_id, with_for_update=True)
    session.execute(delete(DocumentPage).where(DocumentPage.run_id == ticket.run_id))
    for page in output.pages:
        session.add(
            DocumentPage(
                run_id=ticket.run_id,
                document_id=ticket.document_id,
                page_number=page.page_number,
                text=page.text,
                method=page.method,
                ocr_confidence=page.ocr_confidence,
                width=page.width,
                height=page.height,
                image_key=page.image_key,
            )
        )
    finish_stage(row, output.engine)
    enqueue(session, session.scalar(
        select(StageExecution)
        .where(StageExecution.run_id == ticket.run_id, StageExecution.stage == "inference")
        .with_for_update()
    ))
    document.page_count = len(output.pages)
    confidences = [p.ocr_confidence for p in output.pages if p.ocr_confidence is not None]
    states.transition(session, document, S.OCR_COMPLETED, SYSTEM)
    audit.record(
        session,
        SYSTEM,
        "ocr.completed",
        "document",
        document.id,
        details={
            "run_id": str(ticket.run_id),
            "engine": output.engine,
            "pages": len(output.pages),
            "methods": sorted({p.method for p in output.pages}),
            "mean_ocr_confidence": round(sum(confidences) / len(confidences), 3)
            if confidences
            else None,
            "artifact_key": output.artifact_key,
        },
    )
    session.commit()
    return True


def complete_inference(
    session: Session, settings: Settings, ticket: StageTicket, output: InferenceOutput
) -> bool:
    row = fenced_stage(session, ticket)
    if row is None:
        return False
    run = session.get(ProcessingRun, ticket.run_id)
    document = session.get(Document, ticket.document_id, with_for_update=True)
    for model in (ClassificationPrediction, ExtractedField, ValidationResult):
        session.execute(delete(model).where(model.run_id == ticket.run_id))

    cls = output.classification
    cls_threshold = (
        settings.classification_threshold_override
        if settings.classification_threshold_override is not None
        else cls.threshold
    )
    fld_threshold = (
        settings.field_threshold_override
        if settings.field_threshold_override is not None
        else output.field_threshold
    )
    found = {f.name: f.value for f in output.fields}
    outcomes = validation.validate(
        cls.label, {spec.name: found.get(spec.name) for spec in fields_for(cls.label)}
    )
    routing = route(
        cls, output.fields, outcomes, classification_threshold=cls_threshold,
        field_threshold=fld_threshold,
        dates_are_day_first=settings.date_order == "day-first" and not output.shows_month_first,
        # The day of the upload, so that processing it again later gives the same answer.
        only_day_first_is_possible=not output.shows_month_first
        and day_first_is_certain(cls.label, output.fields, document.created_at.date()),
        day_first_fits_terms=day_first_fits(
            cls.label, output.fields, document.created_at.date(), output.payment_days),
        day_first_fits_usual_terms=day_first_fits_usual_terms(
            cls.label, output.fields, document.created_at.date(), output.payment_days),
        vendor_in_letterhead=output.vendor_in_letterhead
        and not _known_with_another_iban(session, document, output),
        supplier_approvals=_supplier_approvals(session, document, output),
        ocr_checks_skipped=output.ocr_checks_skipped,
    )

    _store_prediction(session, run, cls, cls_threshold)
    _store_fields(session, run, output, routing, fld_threshold)
    _store_outcomes(session, run, outcomes)
    finish_stage(row, f"{cls.model_name}:{cls.model_version}+{output.extractor_version}")
    run.status = "succeeded"
    run.finished_at = utcnow()
    run.routing = routing.as_dict()
    _record_decision(session, run, output, outcomes, routing)

    states.transition(session, document, S.IN_REVIEW, SYSTEM)
    if settings.auto_approve_straight_through and not routing.review_required:
        session.flush()  # approval reads this run's prediction and fields back
        review.approve_internal(session, document, run, SYSTEM, mode="auto")
    session.commit()
    return True


def _supplier_approvals(session: Session, document: Document, output: InferenceOutput) -> int:
    """How many earlier invoices of the document's group, with this vendor and this IBAN, people
    approved. Asked only when the vendor would be flagged. The same name with another IBAN counts
    for nothing: that is how invoice fraud looks."""
    fields = {f.name: f for f in output.fields}
    vendor, iban = fields.get("vendor_name"), fields.get("iban")
    if vendor is None or not vendor.value or VENDOR_UNLABELLED not in vendor.review_hints:
        return 0
    if iban is None or not iban.value:  # an invalid one was never approved
        return 0
    return session.scalar(
        select(func.aurora_supplier_approvals(document.id, vendor.value, iban.value))) or 0


def _known_with_another_iban(session: Session, document: Document, output: InferenceOutput) -> bool:
    """Whether people approved invoices of this vendor in the document's group, but none with this
    IBAN, or with none if this one has none. The vendor is then questioned wherever the name stands:
    that is how invoice fraud looks."""
    fields = {f.name: f for f in output.fields}
    vendor, iban = fields.get("vendor_name"), fields.get("iban")
    if vendor is None or not vendor.value or VENDOR_UNLABELLED not in vendor.review_hints:
        return False
    return bool(session.scalar(select(func.aurora_supplier_iban_is_new(
        document.id, vendor.value, iban.value if iban and iban.value else ""))))


def _store_prediction(
    session: Session, run: ProcessingRun, cls: ClassificationOutput, threshold: float
) -> None:
    session.add(
        ClassificationPrediction(
            run_id=run.id,
            document_id=run.document_id,
            model_name=cls.model_name,
            model_version=cls.model_version,
            model_version_id=uuid.UUID(cls.model_version_id) if cls.model_version_id else None,
            dataset_version=cls.dataset_version,
            label=cls.label,
            confidence=cls.confidence,
            probabilities=cls.probabilities,
            threshold=threshold,
            latency_ms=cls.latency_ms,
        )
    )


def _store_fields(
    session: Session, run: ProcessingRun, output: InferenceOutput, routing: Routing, threshold: float
) -> None:
    """One row for each field of the document type, also for those that weren't found."""
    by_name = {f.name: f for f in output.fields}
    for spec in fields_for(output.classification.label):
        out = by_name.get(spec.name)
        session.add(
            ExtractedField(
                run_id=run.id,
                document_id=run.document_id,
                name=spec.name,
                data_type=spec.data_type,
                required=spec.required,
                raw_value=out.raw_value if out else None,
                value=out.value if out else None,
                confidence=out.confidence if out else None,
                threshold=threshold,
                page_number=out.page_number if out else None,
                span_start=out.span_start if out else None,
                span_end=out.span_end if out else None,
                bboxes=[b.model_dump() for b in out.bboxes] if out else [],
                extractor_version=output.extractor_version,
                review_reasons=routing.field_reasons.get(spec.name, []),
            )
        )


def _store_outcomes(
    session: Session, run: ProcessingRun, outcomes: list[validation.RuleOutcome]
) -> None:
    for o in outcomes:
        session.add(
            ValidationResult(
                run_id=run.id,
                phase="prediction",
                rule_id=o.rule_id,
                ruleset_version=validation.RULESET_VERSION,
                field_name=o.field_name,
                severity=o.severity,
                passed=o.passed,
                message=o.message,
            )
        )


def _record_decision(
    session: Session,
    run: ProcessingRun,
    output: InferenceOutput,
    outcomes: list[validation.RuleOutcome],
    routing: Routing,
) -> None:
    """Metrics and audit events: what was predicted, what failed validation, where it goes."""
    cls = output.classification
    decision = routing.as_dict()["decision"]
    metrics.PREDICTIONS.labels(model=cls.model_name, version=cls.model_version, label=cls.label).inc()
    metrics.ROUTING.labels(decision=decision).inc()
    failed = [o.severity for o in outcomes if not o.passed]
    events = {
        "prediction.recorded": {
            "run_id": str(run.id),
            "model": cls.model_name,
            "model_version": cls.model_version,
            "dataset_version": cls.dataset_version,
            "label": cls.label,
            "confidence": round(cls.confidence, 4),
            "extractor_version": output.extractor_version,
        },
        "validation.completed": {
            "ruleset_version": validation.RULESET_VERSION,
            "errors": failed.count("error"),
            "warnings": failed.count("warning"),
        },
        "routing.decided": {
            "decision": decision,
            "document_reasons": [r["code"] for r in routing.document_reasons],
            "fields_flagged": sorted(routing.field_reasons),
            "dates_settled_by_setting": sorted(routing.dates_settled_by_setting),
            "dates_settled_by_elimination": sorted(routing.dates_settled_by_elimination),
            "dates_settled_by_terms": sorted(routing.dates_settled_by_terms),
            "dates_settled_by_usual_terms": sorted(routing.dates_settled_by_usual_terms),
            "vendor_settled_by_letterhead": routing.vendor_settled_by_letterhead,
            "known_supplier_invoices": routing.known_supplier_invoices,
        },
    }
    for action, details in events.items():
        audit.record(session, SYSTEM, action, "document", run.document_id, details=details)

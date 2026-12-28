"""Store what the OCR and inference workers found, and route the document."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import SYSTEM
from app.core import metrics
from app.core.config import Settings
from app.core.db import utcnow
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.workflows import review, states, validation
from app.workflows.contracts import (
    ClassificationOutput,
    FieldOutput,
    InferenceOutput,
    OcrOutput,
)
from app.workflows.contracts import TypeReading as Reading
from app.workflows.models import (
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    StageExecution,
    TypeReading,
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
from app.workflows.schemas import DOCUMENT_TYPES, fields_for

log = logging.getLogger(__name__)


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
                lost_marks=page.lost_marks,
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
    for model in (ClassificationPrediction, ExtractedField, TypeReading, ValidationResult):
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
    chosen = Reading(document_type=cls.label, fields=output.fields,
                     vendor_in_letterhead=output.vendor_in_letterhead,
                     vendor_is_shown=output.vendor_is_shown)

    def judge(reading: Reading) -> tuple[list[validation.RuleOutcome], Routing]:
        return _judge(session, settings, document, output, reading, cls_threshold, fld_threshold)

    outcomes, routing = judge(chosen)
    _store_prediction(session, run, cls, cls_threshold)
    fields = _field_rows(chosen, routing, fld_threshold, output.extractor_version)
    checks = _check_rows(outcomes)
    session.add_all(ExtractedField(run_id=run.id, document_id=run.document_id, **f) for f in fields)
    session.add_all(ValidationResult(run_id=run.id, **c) for c in checks)
    # The chosen type's reading too: a reviewer may change the type and change it back.
    _store_reading(session, run, cls.label, fields, checks, routing)
    for reading in output.other_readings:
        _store_other_reading(session, run, reading, judge, fld_threshold, output.extractor_version)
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


def _judge(
    session: Session,
    settings: Settings,
    document: Document,
    output: InferenceOutput,
    reading: Reading,
    classification_threshold: float,
    field_threshold: float,
) -> tuple[list[validation.RuleOutcome], Routing]:
    """Check what one type's rules found, and decide what a person has to look at."""
    label, fields = reading.document_type, reading.fields
    received = document.created_at.date()  # so that processing it again later gives the same answer
    found = {f.name: f.value for f in fields}
    outcomes = validation.validate(label, {spec.name: found.get(spec.name) for spec in fields_for(label)})
    new_account = _account_is_new(session, document, label, fields)
    routing = route(
        output.classification.model_copy(update={"label": label}), fields, outcomes,
        classification_threshold=classification_threshold,
        field_threshold=field_threshold,
        dates_are_day_first=settings.date_order == "day-first" and not output.shows_month_first,
        only_day_first_is_possible=not output.shows_month_first
        and day_first_is_certain(label, fields, received),
        day_first_fits_terms=day_first_fits(label, fields, received, output.payment_days),
        day_first_fits_usual_terms=day_first_fits_usual_terms(
            label, fields, received, output.payment_days),
        vendor_in_letterhead=reading.vendor_in_letterhead and not new_account,
        vendor_is_shown=reading.vendor_is_shown and not new_account,
        supplier_approvals=_supplier_approvals(session, document, fields),
        account_is_new=new_account,
        own_names=settings.own_name_list,
        ocr_checks_skipped=output.ocr_checks_skipped,
        type_is_shown=output.type_is_shown and label == output.classification.label,
    )
    return outcomes, routing


def _account(fields: dict[str, FieldOutput]) -> tuple[str, str]:
    """The invoice's IBAN and its British account, as the database compares them; '' if not read."""
    iban, sort_code, number = (f.value if (f := fields.get(name)) else None
                               for name in ("iban", "sort_code", "account_number"))
    return iban or "", f"{sort_code} {number}" if sort_code and number else ""


def _supplier_approvals(session: Session, document: Document, read: list[FieldOutput]) -> int:
    """How many earlier invoices of the document's group, with this vendor and this account, people
    approved. Asked only when the vendor would be flagged. The same name with another account counts
    for nothing: that is how invoice fraud looks."""
    fields = {f.name: f for f in read}
    vendor, account = fields.get("vendor_name"), _account(fields)
    if vendor is None or not vendor.value or VENDOR_UNLABELLED not in vendor.review_hints:
        return 0
    if not any(account):  # an invalid IBAN was never approved
        return 0
    return session.scalar(
        select(func.aurora_supplier_approvals(document.id, vendor.value, *account))) or 0


def _account_is_new(session: Session, document: Document, label: str, read: list[FieldOutput]) -> bool:
    """Whether people approved invoices of this vendor in the document's group, but none with this
    account, or with none if this one has none: that is how invoice fraud looks."""
    fields = {f.name: f for f in read}
    vendor = fields.get("vendor_name")
    if label != "invoice" or vendor is None or not vendor.value:
        return False
    return bool(session.scalar(select(func.aurora_supplier_account_is_new(
        document.id, vendor.value, *_account(fields)))))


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


def _field_rows(
    reading: Reading, routing: Routing, threshold: float, extractor_version: str
) -> list[dict]:
    """One row of `extracted_fields` for each field of the document type, also for those that
    weren't found."""
    by_name = {f.name: f for f in reading.fields}
    rows = []
    for spec in fields_for(reading.document_type):
        out = by_name.get(spec.name)
        rows.append({
            "name": spec.name,
            "data_type": spec.data_type,
            "required": spec.required,
            "raw_value": out.raw_value if out else None,
            "value": out.value if out else None,
            "confidence": out.confidence if out else None,
            "threshold": threshold,
            "page_number": out.page_number if out else None,
            "span_start": out.span_start if out else None,
            "span_end": out.span_end if out else None,
            "bboxes": [b.model_dump() for b in out.bboxes] if out else [],
            "extractor_version": extractor_version,
            "review_reasons": routing.field_reasons.get(spec.name, []),
        })
    return rows


def _check_rows(outcomes: list[validation.RuleOutcome]) -> list[dict]:
    """Rows of `validation_results`."""
    return [{
        "phase": "prediction",
        "rule_id": o.rule_id,
        "ruleset_version": validation.RULESET_VERSION,
        "field_name": o.field_name,
        "severity": o.severity,
        "passed": o.passed,
        "message": o.message,
    } for o in outcomes]


def _store_reading(session: Session, run: ProcessingRun, document_type: str, fields: list[dict],
                   checks: list[dict], routing: Routing) -> None:
    session.add(TypeReading(run_id=run.id, document_id=run.document_id, document_type=document_type,
                            fields=fields, checks=checks, routing=routing.as_dict()))


def _store_other_reading(session: Session, run: ProcessingRun, reading: Reading, judge,
                         threshold: float, extractor_version: str) -> None:
    """Only needed if a reviewer changes the type, so a failure costs the reading and not the
    document. A database error is not one: the transaction can't go on after it."""
    if reading.document_type not in DOCUMENT_TYPES:
        return
    try:
        outcomes, routing = judge(reading)
    except SQLAlchemyError:
        raise
    except Exception:
        log.exception("judging the document as another type failed",
                      extra={"run_id": str(run.id), "document_type": reading.document_type})
        return
    _store_reading(session, run, reading.document_type,
                   _field_rows(reading, routing, threshold, extractor_version),
                   _check_rows(outcomes), routing)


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
            "vendor_settled_by_signs": routing.vendor_settled_by_signs,
            "known_supplier_invoices": routing.known_supplier_invoices,
            "type_settled_by_evidence": routing.type_settled_by_evidence,
        },
    }
    for action, details in events.items():
        audit.record(session, SYSTEM, action, "document", run.document_id, details=details)

"""Human-in-the-loop review.

Every decision is stored as an immutable `ReviewDecision` with reviewer identity
and before/after values, and an audit event that references it (audit events
carry no field values, so they stay free of personal data).

Approval rules (AI governance):
* only a human with the review permission can approve (unless straight-through
  auto approval is explicitly enabled by configuration);
* fields flagged for review must be explicitly resolved first;
* so must a language model's suggestion that differs from the field's value or the type;
* every required field needs a final value;
* deterministic validation is re-run on the final values and errors block approval.

An approved result stays published while its document is reprocessed and reviewed
again. A new approval replaces it; a rejection withdraws it.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core import metrics
from app.core.config import Settings, is_this_computer
from app.core.db import utcnow
from app.core.errors import Conflict, InvalidState, NotFound, ValidationFailed
from app.documents import access
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.identity.policy import Permission, Principal
from app.workflows import known_shops, publishing, states, suggestions, validation
from app.workflows.models import (
    ApprovedResult,
    ClassificationPrediction,
    ExtractedField,
    ProcessingRun,
    ReviewDecision,
    TypeReading,
    ValidationResult,
)
from app.workflows.schemas import DOCUMENT_TYPES, SCHEMA_VERSION, field_spec, fields_for, is_required

FIELD_ACTIONS = {"confirm", "correct", "reject"}


def normalize_input(data_type: str, value: str) -> str:
    """Normalize a reviewer-entered value to the canonical stored representation."""
    value = value.strip()
    if not value:
        raise ValidationFailed("Value must not be empty")
    if data_type == "date":
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(value, fmt).date().isoformat()
            except ValueError:
                continue
        raise ValidationFailed("Dates must be entered as YYYY-MM-DD")
    if data_type == "money":
        cleaned = re.sub(r"\s", "", value)
        if re.fullmatch(r"\d{1,3}(,\d{3})*(\.\d{1,2})?|\d+(\.\d{1,2})?", cleaned, re.ASCII):
            cleaned = cleaned.replace(",", "")
        elif re.fullmatch(r"\d{1,3}(\.\d{3})*(,\d{1,2})?|\d+(,\d{1,2})?", cleaned, re.ASCII):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:  # Decimal would also take "NaN" and "1e15"
            raise ValidationFailed("Amounts must be numeric, e.g. 1234.50")
        amount = Decimal(cleaned)
        if amount >= validation.AMOUNT_LIMIT:
            raise ValidationFailed(f"Amounts must be below {validation.AMOUNT_LIMIT:,}")
        return str(amount.quantize(Decimal("0.01")))
    if data_type == "currency":
        return value.upper()
    if data_type in {"iban", "reference"}:
        return value.replace(" ", "").upper() if data_type == "iban" else value.upper()
    if data_type == "sort_code":
        digits = re.sub(r"[\s-]", "", value)
        if not re.fullmatch(r"[0-9]{6}", digits):
            raise ValidationFailed("Sort codes have six digits, e.g. 10-20-30")
        return f"{digits[:2]}-{digits[2:4]}-{digits[4:]}"
    if data_type == "account_number":
        digits = re.sub(r"\s", "", value)
        if not re.fullmatch(r"[0-9]{8}", digits):
            raise ValidationFailed("Account numbers have eight digits; put zeros before a shorter one")
        return digits
    return re.sub(r"\s+", " ", value)


def _as_entered(data_type: str, values: list[str]) -> list[str]:
    """The values as `normalize_input` stores them, without those that nobody could enter: a
    suggestion comes from the page, where an amount above the limit may be printed."""
    entered = []
    for value in values:
        try:
            entered.append(normalize_input(data_type, value))
        except ValidationFailed:
            continue
    return entered


def _current_run(session: Session, document: Document) -> ProcessingRun:
    if document.current_run_id is None:
        raise InvalidState("Document has no processing run")
    run = session.get(ProcessingRun, document.current_run_id)
    assert run is not None
    return run


def _require_in_review(document: Document) -> None:
    if document.status != S.IN_REVIEW:
        raise InvalidState(f"Document is {document.status}, not IN_REVIEW")


def _effective_type(session: Session, document: Document, run: ProcessingRun) -> str:
    if document.document_type:
        return document.document_type
    pred = session.scalar(
        select(ClassificationPrediction).where(ClassificationPrediction.run_id == run.id)
    )
    if pred is None:
        raise InvalidState("Document has no classification")
    return pred.label


def _decision(
    session: Session,
    principal_actor: Actor,
    document: Document,
    run: ProcessingRun,
    action: str,
    target: str,
    before: dict | None,
    after: dict | None,
    comment: str | None,
) -> ReviewDecision:
    decision = ReviewDecision(
        document_id=document.id,
        run_id=run.id,
        reviewer_id=principal_actor.id,
        reviewer_label=principal_actor.label,
        action=action,
        target=target,
        before=before,
        after=after,
        comment=comment,
    )
    session.add(decision)
    session.flush()
    audit.record(
        session,
        principal_actor,
        f"review.{action}",
        "document",
        document.id,
        details={"target": target, "review_decision_id": str(decision.id), "run_id": str(run.id)},
    )
    metrics.REVIEW_ACTIONS.labels(action=action).inc()
    return decision


def _field_state(f: ExtractedField) -> dict:
    return {"value": f.final_value if f.status != "pending" else f.value, "status": f.status}


def review_field(
    session: Session,
    principal: Principal,
    document_id: uuid.UUID,
    field_id: uuid.UUID,
    *,
    action: str,
    value: str | None = None,
    comment: str | None = None,
) -> tuple[ExtractedField, str]:
    """The field after the decision, and the document's type."""
    if action not in FIELD_ACTIONS:
        raise ValidationFailed(f"Unknown action {action}")
    document = access.get_document_for(
        session, principal, document_id, Permission.DOCUMENT_REVIEW, for_update=True
    )
    _require_in_review(document)
    run = _current_run(session, document)
    field = session.get(ExtractedField, field_id)
    if field is None or field.run_id != run.id:
        raise NotFound("Field not found")
    document_type = _effective_type(session, document, run)
    before = _field_state(field)
    offered = [value for a in suggestions.undecided(
        suggestions.current(session, run.id, document_type), [field])
        for value in (a["value"], a.get("other")) if value]
    suggested_by = None
    if action == "confirm":
        if not field.value:
            raise ValidationFailed("A missing value cannot be confirmed; enter a correction")
        field.final_value = field.value
        field.status = "confirmed"
    elif action == "correct":
        if value is None:
            raise ValidationFailed("A corrected value is required")
        normalized = normalize_input(field.data_type, value)
        field.final_value = normalized
        field.status = "corrected" if normalized != field.value else "confirmed"
        if normalized in _as_entered(field.data_type, offered):
            request = suggestions.current(session, run.id, document_type)
            suggested_by = request.model if request else None
    else:
        if is_required(document_type, field.name, field.required):
            raise ValidationFailed("Required fields cannot be rejected; enter a correction")
        field.final_value = None
        field.status = "rejected"
    field.reviewed_by = principal.id
    field.reviewed_at = utcnow()
    document.updated_at = utcnow()
    _decision(
        session,
        principal.actor,
        document,
        run,
        f"{action}_field",
        field.name,
        before,
        _field_state(field) | ({"suggested_by": suggested_by} if suggested_by else {}),
        comment,
    )
    session.commit()
    return field, document_type


@dataclass(frozen=True)
class Suggestions:
    """What the reviewer is shown about the connected language model for one document."""

    available: bool  # a model is connected, and this document may be sent to it
    model: str | None = None
    service: str | None = None
    external: bool = False
    status: str = "none"  # none | waiting | ready | failed
    error: str | None = None
    asked: tuple[str, ...] = ()  # the fields the question was, or would be, about; also "document_type"
    document_type: str | None = None  # the type the model named
    type_open: bool = False  # it differs from the document's, and nobody has decided about it
    items: tuple[dict, ...] = ()  # undecided ones: field, value, page


def _worth_asking(session: Session, document: Document, run: ProcessingRun) -> list[str]:
    asked = suggestions.worth_asking(_fields_of(session, run).values())
    if document.document_type is None:  # nobody has decided about the type
        prediction = session.scalar(
            select(ClassificationPrediction).where(ClassificationPrediction.run_id == run.id))
        shown = (run.routing or {}).get("type_settled_by_evidence")
        if prediction and prediction.confidence < prediction.threshold and not shown:
            return [suggestions.TYPE, *asked]
    return asked


def _suggestions(session: Session, settings: Settings, document: Document) -> Suggestions:
    if document.status != S.IN_REVIEW or not settings.llm_allows(document.access_group):
        return Suggestions(available=False)
    run = _current_run(session, document)
    request = suggestions.current(session, run.id, _effective_type(session, document, run))
    status = suggestions.shown_status(request)
    return Suggestions(
        available=True,
        model=request.model if request else settings.llm_model,
        service=request.service if request else settings.llm_service,
        external=settings.llm_external and not is_this_computer(settings.llm_url),
        status=status,
        error=(request.error or suggestions.NO_ANSWER) if request and status == "failed" else None,
        # After a failure the next question is about what is still open now.
        asked=tuple(_worth_asking(session, document, run) if request is None or status == "failed"
                    else request.asked),
        document_type=suggestions.type_answer(request),
        type_open=suggestions.type_is_open(request, document),
        items=tuple(suggestions.undecided(request, _fields_of(session, run).values())),
    )


def get_suggestions(
    session: Session, settings: Settings, principal: Principal, document_id: uuid.UUID
) -> Suggestions:
    document = access.get_document_for(session, principal, document_id, Permission.DOCUMENT_REVIEW)
    return _suggestions(session, settings, document)


def ask_for_suggestions(
    session: Session, settings: Settings, principal: Principal, document_id: uuid.UUID
) -> Suggestions:
    """Queue the document's text for the connected language model. Asking again while an answer is
    awaited or there changes nothing."""
    document = access.get_document_for(
        session, principal, document_id, Permission.DOCUMENT_REVIEW, for_update=True
    )
    _require_in_review(document)
    if not settings.llm_url:
        raise InvalidState("No language model is connected")
    if not settings.llm_allows(document.access_group):
        raise InvalidState("Documents of this group may not be sent to a language model")
    run = _current_run(session, document)
    document_type = _effective_type(session, document, run)
    if suggestions.shown_status(suggestions.current(session, run.id, document_type)) in {"none", "failed"}:
        asked = _worth_asking(session, document, run)
        if not asked:
            raise InvalidState("Nothing is missing or in doubt, so there is nothing to ask")
        suggestions.add(session, settings, document, document_type, asked, principal.id)
        audit.record(
            session, principal.actor, "suggestions.request", "document", document.id,
            details={"run_id": str(run.id), "model": settings.llm_model, "service": settings.llm_service,
                     "external": settings.llm_external and not is_this_computer(settings.llm_url),
                     "fields": len(asked) - (suggestions.TYPE in asked), "type": suggestions.TYPE in asked},
        )
        session.commit()
    return _suggestions(session, settings, document)


def _check_expected_version(
    document: Document,
    expected_run_id: uuid.UUID | None,
    expected_updated_at: datetime | None,
) -> None:
    if expected_run_id is not None and document.current_run_id != expected_run_id:
        raise Conflict("The document was reprocessed while you were reviewing it. Reload before deciding.")
    if expected_updated_at is not None and document.updated_at != expected_updated_at:
        raise Conflict("The document changed while you were reviewing it. Reload before deciding.")


def _fields_of(session: Session, run: ProcessingRun) -> dict[str, ExtractedField]:
    return {f.name: f for f in session.scalars(
        select(ExtractedField).where(ExtractedField.run_id == run.id))}


def _with_known_shop(
    session: Session, document: Document, run: ProcessingRun, reading: TypeReading
) -> TypeReading:
    """A receipt's reading, its shop compared with the shops people have approved. The stored reading
    stays as it is."""
    was = next(f for f in reading.fields if f["name"] == known_shops.SHOP)
    shop = known_shops.improve(session, document, run.id, was)
    if shop is was:
        return reading
    present = {"passed": True, "message": "Shop is present"}
    missing = (shop["name"], "required_field_present")
    return TypeReading(
        document_type=reading.document_type,
        fields=[shop if f is was else f for f in reading.fields],
        checks=[{**c, **present} if (c["field_name"], c["rule_id"]) == missing else c
                for c in reading.checks],
        routing={**reading.routing, "field_reasons": {
            **reading.routing["field_reasons"], shop["name"]: shop["review_reasons"]}},
    )


def _use_reading(
    session: Session, document: Document, run: ProcessingRun, reading: TypeReading
) -> None:
    """Replace the run's fields with what the worker read by the new type's rules. A field a
    person has decided stays as decided, if the new type has it."""
    names = {f["name"] for f in reading.fields}
    decided = {}
    for name, field in _fields_of(session, run).items():
        if name in names and field.status != "pending":
            decided[name] = field.review_reasons
        else:
            session.delete(field)
    session.flush()  # before the new rows, which can have the same names
    if reading.document_type == "receipt" and known_shops.SHOP not in decided:
        reading = _with_known_shop(session, document, run, reading)
    for f in reading.fields:
        if f["name"] not in decided:
            session.add(ExtractedField(run_id=run.id, document_id=run.document_id, **f))
    session.add_all(ValidationResult(run_id=run.id, **c) for c in reading.checks)
    # How sure the model was is about the type it chose, so that reason stays as it was.
    unsure = "classification_low_confidence"
    old = (run.routing or {}).get("document_reasons") or []
    reasons = {**reading.routing["field_reasons"], **decided}
    run.routing = {
        **(run.routing or {}),
        **{k: v for k, v in reading.routing.items() if k != "decision"},  # it was the model's type's
        "review_required": True,
        "document_reasons": [r for r in old if r["code"] == unsure]
        + [r for r in reading.routing["document_reasons"] if r["code"] != unsure],
        "field_reasons": {name: why for name, why in reasons.items() if why},
    }


def _align_fields(session: Session, run: ProcessingRun, document_type: str) -> None:
    """Without a reading (a run from before there were any, or one whose rules failed): drop the
    fields the new type doesn't have, and add empty ones for the reviewer to fill in."""
    existing = _fields_of(session, run)
    new_specs = {s.name: s for s in fields_for(document_type)}
    for name, f in existing.items():
        if name not in new_specs:
            session.delete(f)
    extractor_version = next(iter(existing.values())).extractor_version if existing else "manual"
    added_reason = [{"code": "reclassified", "message": "Enter value after reclassification"}]
    for name, spec in new_specs.items():
        if name not in existing:
            session.add(
                ExtractedField(
                    run_id=run.id,
                    document_id=run.document_id,
                    name=name,
                    data_type=spec.data_type,
                    required=spec.required,
                    extractor_version=extractor_version,
                    review_reasons=added_reason,
                )
            )
    # So that results and the review queue show the new type's fields.
    if isinstance(run.routing, dict):
        old_reasons = run.routing.get("field_reasons") or {}
        new_reasons = {name: old_reasons[name] for name in new_specs if name in old_reasons}
        for name in new_specs:
            if name not in existing:
                new_reasons[name] = added_reason
        run.routing = {**run.routing, "review_required": True, "field_reasons": new_reasons}


def drop_readings(session: Session, document: Document) -> None:
    """The readings by type are kept only while a reviewer can still change the type."""
    session.execute(delete(TypeReading).where(TypeReading.document_id == document.id))


def _suggested_by(session: Session, run: ProcessingRun) -> dict[str, str]:
    """Field -> the language model whose suggestion a person took over as the final value."""
    latest = {d.target: (d.after or {}).get("suggested_by") for d in session.scalars(
        select(ReviewDecision)
        .where(ReviewDecision.run_id == run.id, ReviewDecision.action.like("%\\_field"))
        .order_by(ReviewDecision.created_at))}
    return {name: model for name, model in latest.items() if model}


def _type_suggested_by(session: Session, run: ProcessingRun) -> str | None:
    """The language model whose type a person took over, unless it was changed again later."""
    latest = session.scalar(
        select(ReviewDecision)
        .where(ReviewDecision.run_id == run.id, ReviewDecision.target == "document_type")
        .order_by(ReviewDecision.created_at.desc()).limit(1))
    return (latest.after or {}).get("suggested_by") if latest else None


def reclassify(
    session: Session,
    principal: Principal,
    document_id: uuid.UUID,
    document_type: str,
    comment: str | None = None,
    *,
    expected_run_id: uuid.UUID | None = None,
    expected_updated_at: datetime | None = None,
) -> Document:
    if document_type not in DOCUMENT_TYPES:
        raise ValidationFailed("Unknown document type", allowed=sorted(DOCUMENT_TYPES))
    document = access.get_document_for(
        session, principal, document_id, Permission.DOCUMENT_REVIEW, for_update=True
    )
    _require_in_review(document)
    _check_expected_version(document, expected_run_id, expected_updated_at)
    run = _current_run(session, document)
    previous = _effective_type(session, document, run)
    request = suggestions.current(session, run.id, previous)
    if previous == document_type:
        if not suggestions.type_is_open(request, document):
            raise ValidationFailed("Document already has this type")
        # A decision against the type the language model suggested. The fields stay as they are.
        document.document_type = document_type
        document.updated_at = utcnow()
        _decision(session, principal.actor, document, run, "confirm_type", "document_type",
                  {"document_type": previous}, {"document_type": document_type}, comment)
        suggestions.drop(session, document.id)  # the values weren't asked about yet: now they can be
        session.commit()
        return document
    taken_over = (suggestions.type_is_open(request, document)
                  and suggestions.type_answer(request) == document_type)
    document.document_type = document_type
    document.updated_at = utcnow()
    # The failed checks of the old type go; the new type's come from its reading, if there is one.
    session.execute(
        delete(ValidationResult).where(
            ValidationResult.run_id == run.id, ValidationResult.phase == "prediction"
        )
    )
    reading = session.scalar(
        select(TypeReading).where(
            TypeReading.run_id == run.id, TypeReading.document_type == document_type
        )
    )
    if reading is not None:
        _use_reading(session, document, run, reading)
    else:
        _align_fields(session, run, document_type)
    _decision(
        session,
        principal.actor,
        document,
        run,
        "reclassify",
        "document_type",
        {"document_type": previous},
        {"document_type": document_type,
         **({"suggested_by": request.model} if request and taken_over else {})},
        comment,
    )
    session.commit()
    return document


def approve(
    session: Session,
    principal: Principal,
    document_id: uuid.UUID,
    comment: str | None = None,
    *,
    expected_run_id: uuid.UUID | None = None,
    expected_updated_at: datetime | None = None,
) -> ApprovedResult:
    document = access.get_document_for(
        session, principal, document_id, Permission.DOCUMENT_REVIEW, for_update=True
    )
    _require_in_review(document)
    _check_expected_version(document, expected_run_id, expected_updated_at)
    run = _current_run(session, document)
    result = approve_internal(session, document, run, principal.actor, mode="human", comment=comment)
    session.commit()
    return result


def _retire_approved_results(session: Session, document: Document) -> list[uuid.UUID]:
    """Stop publishing the document's approved result, if it has one. Returns what was retired."""
    return list(
        session.scalars(
            update(ApprovedResult)
            .where(ApprovedResult.document_id == document.id, ApprovedResult.superseded_at.is_(None))
            .values(superseded_at=utcnow())
            .returning(ApprovedResult.id)
        )
    )


def approve_internal(
    session: Session,
    document: Document,
    run: ProcessingRun,
    actor: Actor,
    *,
    mode: str,
    comment: str | None = None,
) -> ApprovedResult:
    doc_type = _effective_type(session, document, run)
    fields = list(session.scalars(select(ExtractedField).where(ExtractedField.run_id == run.id)))

    unresolved = [f.name for f in fields if f.status == "pending" and f.review_reasons]
    if unresolved:
        raise InvalidState("Flagged fields must be reviewed before approval", fields=unresolved)

    # Straight-through approval happens before anybody could ask, with a role that can't look.
    suggested_by: dict[str, str] = {}
    type_suggested_by: str | None = None
    if mode == "human":
        request = suggestions.current(session, run.id, doc_type)
        if suggestions.type_is_open(request, document):
            raise InvalidState("Decide about the document type the language model suggests before approval")
        open_suggestions = suggestions.undecided(request, fields)
        if open_suggestions:
            raise InvalidState("Decide about the language model's suggestions before approval",
                               fields=[a["field"] for a in open_suggestions])
        suggested_by = _suggested_by(session, run)
        type_suggested_by = _type_suggested_by(session, run)

    final: dict[str, str | None] = {}
    for f in fields:
        if f.status == "pending":  # unflagged: accepted as predicted on approval
            final[f.name] = f.value
        elif f.status == "rejected":
            final[f.name] = None
        else:
            final[f.name] = f.final_value

    outcomes = validation.validate(doc_type, final, date.today())
    errors = validation.blocking_errors(outcomes)
    if errors:
        raise InvalidState(
            "Correct these values before approval, or reject the fields that are optional",
            errors=[{"rule": e.rule_id, "field": e.field_name, "message": e.message} for e in errors],
        )

    for f in fields:
        if f.status == "pending":
            f.status = "confirmed"
            f.final_value = f.value
    for o in outcomes:
        session.add(
            ValidationResult(
                run_id=run.id,
                phase="approval",
                rule_id=o.rule_id,
                ruleset_version=validation.RULESET_VERSION,
                field_name=o.field_name,
                severity=o.severity,
                passed=o.passed,
                message=o.message,
            )
        )
    pred = session.scalar(
        select(ClassificationPrediction).where(ClassificationPrediction.run_id == run.id)
    )
    _retire_approved_results(session, document)
    amount = next((final.get(s.name) for s in fields_for(doc_type) if s.data_type == "money"), None)
    # Takes a lock that every approval and withdrawal needs: only quick database work follows.
    published = publishing.record_approval(session, document.id)
    result = ApprovedResult(
        document_id=document.id,
        run_id=run.id,
        schema_version=SCHEMA_VERSION,
        document_type=doc_type,
        fields={k: v for k, v in final.items() if field_spec(doc_type, k)},
        provenance={
            "run_id": str(run.id),
            "model_name": pred.model_name if pred else None,
            "model_version": pred.model_version if pred else None,
            "model_version_id": str(pred.model_version_id) if pred and pred.model_version_id else None,
            "dataset_version": pred.dataset_version if pred else None,
            "predicted_type": pred.label if pred else None,
            "predicted_confidence": pred.confidence if pred else None,
            "type_corrected": bool(pred and pred.label != doc_type),
            # A person took the type over from this language model's suggestion.
            **({"type_suggested_by": type_suggested_by} if type_suggested_by else {}),
            "ruleset_version": validation.RULESET_VERSION,
            "fields": {
                f.name: {
                    "status": f.status,
                    # Where the value was read. A field nothing was read for may hold the place
                    # of its label, which only the reviewer is shown.
                    "page": f.page_number if f.value else None,
                    "span": (
                        [f.span_start, f.span_end] if f.value and f.span_start is not None else None
                    ),
                    "extractor_version": f.extractor_version,
                    "confidence": f.confidence,
                    # A person took this value over from this language model's suggestion.
                    **({"suggested_by": suggested_by[f.name]} if f.name in suggested_by else {}),
                }
                for f in fields
                if field_spec(doc_type, f.name)
            },
        },
        approved_by=actor.label,
        approval_mode=mode,
        amount_total=Decimal(amount).quantize(Decimal("0.01")) if amount else None,
        created_at=published.changed_at,
    )
    session.add(result)
    document.document_type = doc_type
    states.transition(session, document, S.APPROVED, actor, details={"mode": mode})
    drop_readings(session, document)
    if mode == "human":
        suggestions.drop(session, document.id)
    run_obj = run
    _decision(
        session, actor, document, run_obj, "approve", "document", None,
        {"document_type": doc_type, "mode": mode}, comment,
    )
    return result


def reject(
    session: Session,
    principal: Principal,
    document_id: uuid.UUID,
    reason: str,
    *,
    expected_run_id: uuid.UUID | None = None,
    expected_updated_at: datetime | None = None,
) -> Document:
    if not reason or not reason.strip():
        raise ValidationFailed("A rejection reason is required")
    document = access.get_document_for(
        session, principal, document_id, Permission.DOCUMENT_REVIEW, for_update=True
    )
    _require_in_review(document)
    _check_expected_version(document, expected_run_id, expected_updated_at)
    run = _current_run(session, document)
    # The free-text rejection reason stays in review_decisions.comment (redacted on deletion),
    # not in the append-only audit trail.
    states.transition(session, document, S.REJECTED, principal.actor)
    drop_readings(session, document)
    suggestions.drop(session, document.id)
    _decision(
        session, principal.actor, document, run, "reject", "document", None,
        {"status": "REJECTED"}, reason[:2000],
    )
    for result_id in _retire_approved_results(session, document):
        publishing.record_withdrawal(
            session, principal.actor, document.id, "rejected",
            approved_result_id=str(result_id), run_id=str(run.id),
        )
    session.commit()
    return document

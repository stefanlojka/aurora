"""Read-side queries. All document-scoped reads go through `app.documents.access`."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import (
    ColumnElement,
    CompoundSelect,
    Float,
    Integer,
    Select,
    Uuid,
    and_,
    case,
    cast,
    func,
    literal,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.orm import Session

from app.audit.models import AuditEvent
from app.core.db import utcnow
from app.core.errors import NotFound, UnknownPosition
from app.documents import access
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.identity.policy import Permission, Principal
from app.workflows import search_query
from app.workflows.models import (
    ApprovedResult,
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    ResultChange,
    ReviewDecision,
    StageExecution,
    ValidationResult,
)
from app.workflows.schemas import fields_for

# The stages in the order they run, so that a page never shows the inference before its OCR.
STAGE_ORDER = (case({"ocr": 0, "inference": 1}, value=StageExecution.stage, else_=2), StageExecution.stage)


def _stages(session: Session, run_id: uuid.UUID) -> list[StageExecution]:
    stmt = select(StageExecution).where(StageExecution.run_id == run_id).order_by(*STAGE_ORDER)
    return list(session.scalars(stmt))


def document_detail(session: Session, principal: Principal, document_id: uuid.UUID) -> dict:
    document = access.get_document_for(session, principal, document_id, Permission.DOCUMENT_READ)
    run = session.get(ProcessingRun, document.current_run_id) if document.current_run_id else None
    stages = _stages(session, run.id) if run else []
    pred = (
        session.scalar(
            select(ClassificationPrediction).where(ClassificationPrediction.run_id == run.id)
        )
        if run
        else None
    )
    return {"document": document, "run": run, "stages": stages, "prediction": pred}


def predicted_types(session: Session, documents: list[Document]) -> dict[uuid.UUID, str]:
    """Predicted type by document id, for documents the caller has already been allowed to see."""
    run_ids = [d.current_run_id for d in documents if d.current_run_id]
    predictions = session.scalars(
        select(ClassificationPrediction).where(ClassificationPrediction.run_id.in_(run_ids))
    )
    return {p.document_id: p.label for p in predictions}


def results(session: Session, principal: Principal, document_id: uuid.UUID) -> dict:
    document = access.get_document_for(session, principal, document_id, Permission.DOCUMENT_READ)
    if not document.current_run_id:
        return {"document": document, "run": None, "prediction": None, "fields": [], "validation": []}
    run = session.get(ProcessingRun, document.current_run_id)
    pred = session.scalar(
        select(ClassificationPrediction).where(ClassificationPrediction.run_id == run.id)
    )
    # As the type lists its fields. The time of creation can be the same for two of them.
    place = {spec.name: i for i, spec in enumerate(
        fields_for(document.document_type or (pred.label if pred else "")))}
    fields = sorted(
        session.scalars(select(ExtractedField).where(ExtractedField.run_id == run.id)),
        key=lambda f: (place.get(f.name, len(place)), f.name),
    )
    checks = sorted(
        session.scalars(select(ValidationResult).where(ValidationResult.run_id == run.id)),
        key=lambda c: (c.phase, c.rule_id, place.get(c.field_name or "", len(place)), c.field_name or ""),
    )
    approved = session.scalar(
        select(ApprovedResult).where(
            ApprovedResult.document_id == document.id, ApprovedResult.superseded_at.is_(None)
        )
    )
    return {
        "document": document,
        "run": run,
        "prediction": pred,
        "fields": fields,
        "validation": checks,
        "approved": approved,
    }


def pages(session: Session, principal: Principal, document_id: uuid.UUID) -> list[DocumentPage]:
    document = access.get_document_for(session, principal, document_id, Permission.DOCUMENT_READ)
    if not document.current_run_id:
        return []
    return list(
        session.scalars(
            select(DocumentPage)
            .where(DocumentPage.run_id == document.current_run_id)
            .order_by(DocumentPage.page_number)
        )
    )


def page(
    session: Session, principal: Principal, document_id: uuid.UUID, page_number: int
) -> DocumentPage:
    document = access.get_document_for(session, principal, document_id, Permission.DOCUMENT_READ)
    row = session.scalar(
        select(DocumentPage).where(
            DocumentPage.run_id == document.current_run_id,
            DocumentPage.page_number == page_number,
        )
    )
    if row is None:
        raise NotFound("Page not found")
    return row


def extractor_in_use(session: Session) -> str | None:
    """The extraction rules of the last document read, as the worker recorded them
    (`<model>:<version>+<rules>`). None before the first document."""
    engine = session.scalar(
        select(StageExecution.engine)
        .where(StageExecution.stage == "inference", StageExecution.status == "succeeded",
               StageExecution.engine.contains("+", autoescape=True))
        .order_by(StageExecution.finished_at.desc()).limit(1)
    )
    return engine.rsplit("+", 1)[1] if engine else None


def history(session: Session, principal: Principal, document_id: uuid.UUID) -> dict:
    document = access.get_document_for(session, principal, document_id, Permission.DOCUMENT_READ)
    runs = list(
        session.scalars(
            select(ProcessingRun)
            .where(ProcessingRun.document_id == document.id)
            .order_by(ProcessingRun.run_number)
        )
    )
    stages = list(
        session.scalars(
            select(StageExecution)
            .join(ProcessingRun, ProcessingRun.id == StageExecution.run_id)
            .where(StageExecution.run_id.in_([r.id for r in runs]))
            .order_by(ProcessingRun.run_number, *STAGE_ORDER)
        )
    ) if runs else []
    events = list(
        session.scalars(
            select(AuditEvent)
            # Who looked at it is for administrators, in the audit log.
            .where(AuditEvent.resource_type == "document", AuditEvent.resource_id == str(document.id),
                   AuditEvent.action != "document.view")
            .order_by(AuditEvent.id)
        )
    )
    decisions = list(
        session.scalars(
            select(ReviewDecision)
            .where(ReviewDecision.document_id == document.id)
            .order_by(ReviewDecision.created_at)
        )
    )
    return {"runs": runs, "stages": stages, "events": events, "decisions": decisions}


def search(
    session: Session, principal: Principal, query: str, *, limit: int = 20, offset: int = 0
) -> tuple[list[dict], int]:
    """Pages of current runs whose text has the words, also in other forms (`search_query`), or
    with a field value that contains the typed text; and documents whose file name contains it.

    Matching values and file names come first, then pages with the words as typed. The
    authorization filter is part of the SQL query itself, so results the principal may not see
    are never loaded.
    """
    access.require(principal, Permission.DOCUMENT_READ)
    typed = search_query.build(session, query)
    tsquery = cast(typed.broad, TSQUERY)
    visible = (
        access.visible_documents(principal)
        .with_only_columns(Document.id, Document.current_run_id, Document.filename)
        .cte("visible_documents")
    )
    found = _found(query, tsquery, cast(typed.exact, TSQUERY), visible).subquery()
    # A page can be found in several ways but is listed once.
    document = (found.c.document_id, found.c.run_id)
    place = (
        select(
            found.c.document_id,
            found.c.run_id,
            found.c.page,
            func.bool_or(found.c.in_text).label("in_text"),
            func.bool_or(found.c.as_typed).label("as_typed"),
            func.max(found.c.rank).label("rank"),
            func.array_remove(func.array_agg(found.c.field_id), None).label("field_ids"),
            # Of the whole document, so that a file name's match is shown with its pages.
            func.bool_or(func.bool_or(found.c.in_filename)).over(partition_by=document).label("in_filename"),
            func.count().over(partition_by=document).label("places"),
        )
        .group_by(found.c.document_id, found.c.run_id, found.c.page)
        .subquery()
    )
    stmt = (
        select(
            Document,
            place.c.page,
            place.c.in_filename,
            place.c.field_ids,
            case(
                (
                    place.c.in_text,
                    func.ts_headline(
                        search_query.CONFIG,
                        DocumentPage.text,
                        tsquery,
                        "MaxFragments=2, MaxWords=18, MinWords=6, StartSel=<<, StopSel=>>",
                    ),
                ),
                else_="",
            ).label("snippet"),
            place.c.rank,
        )
        .select_from(place)
        .join(
            Document,
            and_(
                Document.id == place.c.document_id,
                # Not `==`: a document that was never processed is found by its file name.
                Document.current_run_id.is_not_distinct_from(place.c.run_id),
            ),
        )
        .outerjoin(
            DocumentPage,
            and_(DocumentPage.run_id == place.c.run_id, DocumentPage.page_number == place.c.page),
        )
    )
    # A file name's own row is only needed when nothing else was found in the document.
    stmt = stmt.where(or_(place.c.page.is_not(None), place.c.places == 1, _any(place.c.field_ids)))
    stmt = access.scope(stmt, principal)
    # Count without the (expensive) snippet column; the same filters apply.
    total = session.scalar(
        select(func.count()).select_from(stmt.with_only_columns(place.c.document_id).subquery())
    ) or 0
    page = stmt.order_by(
        or_(place.c.in_filename, _any(place.c.field_ids)).desc(),
        place.c.as_typed.desc(),
        place.c.rank.desc(),
        Document.id,
        place.c.page.nulls_first(),
    ).limit(min(limit, 100)).offset(offset)
    rows = session.execute(page).all()
    # Only fields of documents that passed the filter above. One deleted since then is left out.
    fields = {f.id: f for f in session.scalars(
        select(ExtractedField).where(ExtractedField.id.in_([i for r in rows for i in r.field_ids]))
    )}
    hits = [
        {
            "document": r.Document,
            "page_number": r.page,
            "snippet": r.snippet,
            "rank": float(r.rank),
            "in_filename": r.in_filename,
            "fields": [
                {"name": f.name, "value": f.value if f.status == "pending" else f.final_value}
                for f in sorted((fields[i] for i in r.field_ids if i in fields), key=lambda f: f.name)
            ],
        }
        for r in rows
    ]
    return hits, total


def _any(array: ColumnElement) -> ColumnElement:
    return func.cardinality(array) > 0


def _found(query: str, broad: ColumnElement, exact: ColumnElement, visible) -> CompoundSelect | Select:
    """Every place with a match, scoped to the caller's visible, non-deleted, current-run
    documents before aggregation so invisible groups and superseded runs are never scanned."""
    no, zero, no_field = literal(False), literal(0.0, Float), null().cast(Uuid)
    vector = DocumentPage.search_vector
    places = [
        select(
            DocumentPage.document_id.label("document_id"),
            DocumentPage.run_id.label("run_id"),
            DocumentPage.page_number.label("page"),
            literal(True).label("in_text"),
            vector.op("@@")(exact).label("as_typed"),
            cast(func.ts_rank(vector, broad), Float).label("rank"),
            no.label("in_filename"),
            no_field.label("field_id"),
        )
        .join(
            visible,
            and_(
                DocumentPage.document_id == visible.c.id,
                DocumentPage.run_id == visible.c.current_run_id,
            ),
        )
        .where(vector.op("@@")(broad))
    ]
    # What the API shows as the field's value: the reviewer's decision, if there is one.
    # A rejected value is gone.
    value = case(
        (ExtractedField.status == "pending", ExtractedField.value), else_=ExtractedField.final_value
    )
    in_value = search_query.contains(value, query)
    in_filename = search_query.contains(visible.c.filename, query)
    if in_value is not None and in_filename is not None:
        places.append(
            select(ExtractedField.document_id, ExtractedField.run_id, ExtractedField.page_number,
                   no, no, zero, no, ExtractedField.id)
            .join(
                visible,
                and_(
                    ExtractedField.document_id == visible.c.id,
                    ExtractedField.run_id == visible.c.current_run_id,
                ),
            )
            .where(in_value)
        )
        places.append(
            select(visible.c.id, visible.c.current_run_id, null().cast(Integer),
                   no, no, zero, literal(True), no_field)
            .where(in_filename)
        )
    return union_all(*places)


def review_queue(
    session: Session, principal: Principal, *, limit: int = 50, offset: int = 0
) -> tuple[list[dict], int]:
    """One page of the review queue and the total number of pending documents.

    Flagged documents come first, then oldest first. The order is applied in SQL so that
    paging is stable and every pending document is reachable.
    """
    access.require(principal, Permission.DOCUMENT_REVIEW)
    stmt = access.scope(
        select(Document, ProcessingRun.routing, ClassificationPrediction)
        .join(ProcessingRun, ProcessingRun.id == Document.current_run_id)
        .outerjoin(ClassificationPrediction, ClassificationPrediction.run_id == ProcessingRun.id)
        .where(Document.status == S.IN_REVIEW.value),
        principal,
    )
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    flagged_first = func.coalesce(ProcessingRun.routing["review_required"].as_boolean(), True)
    page = stmt.order_by(flagged_first.desc(), Document.created_at, Document.id)
    items = []
    for doc, routing, pred in session.execute(page.limit(min(limit, 200)).offset(offset)):
        routing = routing or {}
        reasons = len(routing.get("document_reasons", [])) + sum(
            len(v) for v in routing.get("field_reasons", {}).values()
        )
        items.append(
            {
                "document": doc,
                "prediction": pred,
                "review_required": routing.get("review_required", True),
                "reason_count": reasons,
                "document_reasons": routing.get("document_reasons", []),
                "fields_flagged": sorted(routing.get("field_reasons", {})),
            }
        )
    return items, total


def failed_runs(session: Session, principal: Principal, limit: int = 100) -> list[dict]:
    access.require(principal, Permission.OPERATIONS_MANAGE)
    stmt = access.scope(
        select(Document, ProcessingRun)
        .join(ProcessingRun, ProcessingRun.id == Document.current_run_id)
        .where(Document.status == S.FAILED.value),
        principal,
    ).order_by(ProcessingRun.finished_at.desc().nullslast())
    rows = session.execute(stmt.limit(limit)).all()
    if not rows:
        return []
    run_ids = [run.id for _, run in rows]
    by_run: dict[uuid.UUID, list[StageExecution]] = defaultdict(list)
    for stage in session.scalars(
        select(StageExecution)
        .where(StageExecution.run_id.in_(run_ids))
        .order_by(*STAGE_ORDER)
    ):
        by_run[stage.run_id].append(stage)
    return [{"document": doc, "run": run, "stages": by_run.get(run.id, [])} for doc, run in rows]


def overview(session: Session, principal: Principal) -> dict:
    access.require(principal, Permission.OVERVIEW_READ)
    visible = access.visible_documents(principal).subquery()
    by_status = dict(
        session.execute(select(visible.c.status, func.count()).group_by(visible.c.status)).all()
    )
    since = utcnow() - timedelta(days=1)
    uploaded_24h = session.scalar(
        select(func.count()).select_from(visible).where(visible.c.created_at >= since)
    )
    run_ids = select(visible.c.current_run_id)
    preds = session.execute(
        select(
            ClassificationPrediction.model_name,
            ClassificationPrediction.model_version,
            func.count(),
            func.avg(ClassificationPrediction.confidence),
            func.avg(ClassificationPrediction.latency_ms),
        )
        .where(ClassificationPrediction.run_id.in_(run_ids))
        .group_by(ClassificationPrediction.model_name, ClassificationPrediction.model_version)
    ).all()
    # Group by the label, not the expression again: each JSON key is its own bind
    # parameter, and PostgreSQL can't tell that two of them are the same expression.
    decision = ProcessingRun.routing["decision"].astext.label("decision")
    routing_rows = session.execute(
        select(decision, func.count())
        .where(ProcessingRun.id.in_(run_ids), ProcessingRun.routing.is_not(None))
        .group_by(decision)
    ).all()
    stage_stats = session.execute(
        select(
            StageExecution.stage,
            StageExecution.status,
            func.count(),
            func.avg(StageExecution.duration_ms),
            func.sum(StageExecution.attempts),
        )
        .where(StageExecution.run_id.in_(select(ProcessingRun.id).where(
            ProcessingRun.document_id.in_(select(visible.c.id))
        )))
        .group_by(StageExecution.stage, StageExecution.status)
    ).all()
    field_status = dict(
        session.execute(
            select(ExtractedField.status, func.count())
            .where(ExtractedField.run_id.in_(run_ids))
            .group_by(ExtractedField.status)
        ).all()
    )
    oldest_pending = session.scalar(
        select(func.min(visible.c.created_at)).where(
            visible.c.status.in_([S.RECEIVED, S.QUEUED, S.OCR_RUNNING, S.OCR_COMPLETED,
                                  S.INFERENCE_RUNNING])
        )
    )
    return {
        "documents_by_status": by_status,
        "uploaded_last_24h": uploaded_24h or 0,
        "predictions_by_model": [
            {
                "model_name": m,
                "model_version": v,
                "count": c,
                "avg_confidence": float(a or 0),
                "avg_latency_ms": float(lat) if lat is not None else None,
            }
            for m, v, c, a, lat in preds
        ],
        "routing": dict(routing_rows),
        "stages": [
            {
                "stage": s,
                "status": st,
                "count": c,
                "avg_duration_ms": float(d) if d is not None else None,
                "attempts": int(a or 0),
            }
            for s, st, c, d, a in stage_stats
        ],
        "field_review_status": field_status,
        "oldest_pending_age_s": (utcnow() - oldest_pending).total_seconds()
        if oldest_pending
        else None,
    }


def approved_results(
    session: Session,
    principal: Principal,
    *,
    since: datetime | None = None,
    limit: int = 100,
) -> list[tuple[ApprovedResult, Document]]:
    access.require(principal, Permission.RESULTS_READ)
    stmt = access.scope(
        select(ApprovedResult, Document)
        .join(Document, Document.id == ApprovedResult.document_id)
        .where(ApprovedResult.superseded_at.is_(None)),
        principal,
    )
    if since:
        stmt = stmt.where(ApprovedResult.created_at > since)
    stmt = stmt.order_by(ApprovedResult.created_at).limit(min(limit, 500))
    return [(r, d) for r, d in session.execute(stmt)]


def result_changes(
    session: Session, principal: Principal, *, after: int = 0, limit: int = 100
) -> tuple[list[tuple[ResultChange, Document, ApprovedResult | None]], bool]:
    """What happened to published results after change number `after`, in order, and whether
    there is more. The approved result comes with it, unless it was withdrawn."""
    access.require(principal, Permission.RESULTS_READ)
    # Only of the documents the client may see: the number shows how much goes on.
    newest = session.scalar(access.scope_with_deleted(
        select(func.max(ResultChange.change)).join(Document, Document.id == ResultChange.document_id),
        principal)) or 0
    if after > newest:
        raise UnknownPosition(
            "This position is newer than anything AURORA has recorded, probably because it was "
            "restored from a backup. Start over with after=0, and stop using copies of results "
            "that aren't listed again."
        )
    stmt = access.scope_with_deleted(
        select(ResultChange, Document, ApprovedResult)
        .join(Document, Document.id == ResultChange.document_id)
        .outerjoin(ApprovedResult, and_(ApprovedResult.document_id == ResultChange.document_id,
                                        ApprovedResult.superseded_at.is_(None)))
        .where(ResultChange.change > after),
        principal,
    )
    rows = session.execute(stmt.order_by(ResultChange.change).limit(limit + 1)).all()
    return [(c, d, r) for c, d, r in rows[:limit]], len(rows) > limit


def approved_result(
    session: Session, principal: Principal, document_id: uuid.UUID
) -> tuple[ApprovedResult, Document]:
    access.require(principal, Permission.RESULTS_READ)
    row = session.execute(
        access.scope(
            select(ApprovedResult, Document)
            .join(Document, Document.id == ApprovedResult.document_id)
            .where(ApprovedResult.document_id == document_id, ApprovedResult.superseded_at.is_(None)),
            principal,
        )
    ).first()
    if row is None:
        raise NotFound("No approved result for this document")
    return row[0], row[1]


def iter_feedback_examples(session: Session, *, batch_size: int = 200) -> Iterator[dict]:
    """Stream approved documents as candidate training examples in batches (no N+1 page reads)."""
    rows = session.execute(
        select(ApprovedResult, ClassificationPrediction)
        .join(ClassificationPrediction, ClassificationPrediction.run_id == ApprovedResult.run_id)
        .where(ApprovedResult.superseded_at.is_(None), ApprovedResult.approval_mode == "human")
        .order_by(ApprovedResult.created_at, ApprovedResult.id)
    ).all()
    for start in range(0, len(rows), batch_size):
        chunk = rows[start:start + batch_size]
        run_ids = [result.run_id for result, _ in chunk]
        pages_by_run: dict[uuid.UUID, list[str]] = defaultdict(list)
        for run_id, text in session.execute(
            select(DocumentPage.run_id, DocumentPage.text)
            .where(DocumentPage.run_id.in_(run_ids))
            .order_by(DocumentPage.run_id, DocumentPage.page_number)
        ):
            pages_by_run[run_id].append(text)
        for result, pred in chunk:
            corrected = [
                name for name, f in result.provenance.get("fields", {}).items()
                if f.get("status") == "corrected"
            ]
            yield {
                "document_id": str(result.document_id),
                "approved_result_id": str(result.id),
                "label": result.document_type,
                "predicted_label": pred.label,
                "predicted_confidence": pred.confidence,
                "model_version": f"{pred.model_name}:{pred.model_version}",
                "fields": result.fields,
                "corrected_fields": corrected,
                "reviewer": result.approved_by,
                "pages": pages_by_run.get(result.run_id, []),
            }


@dataclass
class TypeOutcomes:
    """What people did with the documents they approved as one type."""

    documents: int = 0
    suggestions: Counter[str] = field(default_factory=Counter)
    # version of the rules -> field -> what happened to the value
    fields: dict[str, dict[str, Counter[str]]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(Counter)))


def review_outcomes(session: Session, document_type: str | None = None,
                    since: datetime | None = None) -> dict[str, TypeOutcomes]:
    """How often a person kept or changed the suggested type and what the rules read, on the documents
    they approved: counts per approved type, without any value."""
    chosen = [ApprovedResult.superseded_at.is_(None), ApprovedResult.approval_mode == "human"]
    if document_type:
        chosen.append(ApprovedResult.document_type == document_type)
    if since:
        chosen.append(ApprovedResult.created_at >= since)
    counts: dict[str, TypeOutcomes] = defaultdict(TypeOutcomes)
    for approved, label, confidence, threshold in session.execute(
        select(ApprovedResult.document_type, ClassificationPrediction.label,
               ClassificationPrediction.confidence, ClassificationPrediction.threshold)
        .outerjoin(ClassificationPrediction, ClassificationPrediction.run_id == ApprovedResult.run_id)
        .where(*chosen)
    ):
        counts[approved].documents += 1
        if label is not None:
            right = "right" if label == approved else "wrong"
            counts[approved].suggestions[f"{right}, {'sure' if confidence >= threshold else 'unsure'}"] += 1
    for approved, version, name, value, final, status, reasons in session.execute(
        select(ApprovedResult.document_type, ExtractedField.extractor_version, ExtractedField.name,
               ExtractedField.value, ExtractedField.final_value, ExtractedField.status,
               func.jsonb_array_length(ExtractedField.review_reasons))
        .join(ExtractedField, ExtractedField.run_id == ApprovedResult.run_id)
        .where(*chosen)
    ):
        final = value if status == "pending" else final
        if value is None:
            kind = "empty" if final is None else "filled in"
        else:
            kind = ("kept" if final == value else "changed") + (" with a warning" if reasons else "")
        counts[approved].fields[version][name][kind] += 1
    return counts


def feedback_examples(session: Session) -> list[dict]:
    """Approved documents as candidate training examples (human-verified labels)."""
    return list(iter_feedback_examples(session))

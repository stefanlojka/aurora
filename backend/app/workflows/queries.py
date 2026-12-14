"""Read-side queries. All document-scoped reads go through `app.documents.access`."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, cast, func, select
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


def document_detail(session: Session, principal: Principal, document_id: uuid.UUID) -> dict:
    document = access.get_document_for(session, principal, document_id, Permission.DOCUMENT_READ)
    run = session.get(ProcessingRun, document.current_run_id) if document.current_run_id else None
    stages = (
        list(session.scalars(select(StageExecution).where(StageExecution.run_id == run.id)))
        if run
        else []
    )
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
    fields = list(
        session.scalars(
            select(ExtractedField)
            .where(ExtractedField.run_id == run.id)
            .order_by(ExtractedField.created_at, ExtractedField.name)
        )
    )
    checks = list(
        session.scalars(
            select(ValidationResult)
            .where(ValidationResult.run_id == run.id)
            .order_by(ValidationResult.phase, ValidationResult.rule_id)
        )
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
            select(StageExecution).where(StageExecution.run_id.in_([r.id for r in runs]))
        )
    ) if runs else []
    events = list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.resource_type == "document", AuditEvent.resource_id == str(document.id))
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
    """Full-text search over OCR text of current runs, filtered by document access.

    It also finds other forms of the words (`search_query`). Pages with the words as typed
    come first.

    The authorization filter is part of the SQL query itself, so results the
    principal may not see are never loaded.
    """
    access.require(principal, Permission.DOCUMENT_READ)
    typed = search_query.build(session, query)
    tsquery = cast(typed.broad, TSQUERY)
    as_typed = DocumentPage.search_vector.op("@@")(cast(typed.exact, TSQUERY))
    stmt = (
        select(
            Document,
            DocumentPage.page_number,
            func.ts_headline(
                search_query.CONFIG,
                DocumentPage.text,
                tsquery,
                "MaxFragments=2, MaxWords=18, MinWords=6, StartSel=<<, StopSel=>>",
            ).label("snippet"),
            func.ts_rank(DocumentPage.search_vector, tsquery).label("rank"),
        )
        .join(
            DocumentPage,
            and_(
                DocumentPage.document_id == Document.id,
                DocumentPage.run_id == Document.current_run_id,
            ),
        )
        .where(DocumentPage.search_vector.op("@@")(tsquery))
    )
    stmt = access.scope(stmt, principal)
    # Count without the (expensive) snippet column; the same filters apply.
    total = session.scalar(
        select(func.count()).select_from(stmt.with_only_columns(DocumentPage.id).subquery())
    ) or 0
    page = stmt.order_by(
        as_typed.desc(),
        func.ts_rank(DocumentPage.search_vector, tsquery).desc(),
        Document.id,
        DocumentPage.page_number,
    ).limit(min(limit, 100)).offset(offset)
    hits = [
        {"document": doc, "page_number": pn, "snippet": snippet, "rank": float(rank)}
        for doc, pn, snippet, rank in session.execute(page)
    ]
    return hits, total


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
    out = []
    for doc, run in session.execute(stmt.limit(limit)):
        stages = list(session.scalars(select(StageExecution).where(StageExecution.run_id == run.id)))
        out.append({"document": doc, "run": run, "stages": stages})
    return out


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
    newest = session.scalar(select(func.max(ResultChange.change))) or 0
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


def feedback_examples(session: Session) -> list[dict]:
    """Approved documents as candidate training examples (human-verified labels).

    Only approved results are exported, each with the original prediction and
    model version so a curator can see where the model was wrong. Whether an
    example enters a new dataset version is decided by the ML pipeline's
    quality checks, not here.
    """
    rows = session.execute(
        select(ApprovedResult, ClassificationPrediction)
        .join(ClassificationPrediction, ClassificationPrediction.run_id == ApprovedResult.run_id)
        .where(ApprovedResult.superseded_at.is_(None), ApprovedResult.approval_mode == "human")
    ).all()
    out = []
    for result, pred in rows:
        texts = session.scalars(
            select(DocumentPage.text)
            .where(DocumentPage.run_id == result.run_id)
            .order_by(DocumentPage.page_number)
        ).all()
        corrected = [
            name for name, f in result.provenance.get("fields", {}).items()
            if f.get("status") == "corrected"
        ]
        out.append(
            {
                "document_id": str(result.document_id),
                "approved_result_id": str(result.id),
                "label": result.document_type,
                "predicted_label": pred.label,
                "predicted_confidence": pred.confidence,
                "model_version": f"{pred.model_name}:{pred.model_version}",
                "fields": result.fields,
                "corrected_fields": corrected,
                "reviewer": result.approved_by,
                "pages": list(texts),
            }
        )
    return out

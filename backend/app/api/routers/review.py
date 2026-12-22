from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_principal, get_db
from app.api.schemas import (
    MAX_OFFSET,
    Approve,
    ApprovedOut,
    DocumentOut,
    FieldOut,
    FieldReview,
    Reclassify,
    Reject,
    ReviewQueue,
    ReviewQueueItem,
)
from app.identity.policy import Principal
from app.workflows import queries, review

router = APIRouter(tags=["review"])


@router.get("/review/queue", response_model=ReviewQueue)
def review_queue(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=MAX_OFFSET),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> ReviewQueue:
    rows, total = queries.review_queue(session, principal, limit=limit, offset=offset)
    items = [
        ReviewQueueItem(
            document=DocumentOut.model_validate(i["document"]),
            predicted_type=i["prediction"].label if i["prediction"] else None,
            confidence=i["prediction"].confidence if i["prediction"] else None,
            review_required=i["review_required"],
            reason_count=i["reason_count"],
            document_reasons=i["document_reasons"],
            fields_flagged=i["fields_flagged"],
        )
        for i in rows
    ]
    return ReviewQueue(items=items, total=total)


@router.post("/documents/{document_id}/review/fields/{field_id}", response_model=FieldOut)
def review_field(
    document_id: uuid.UUID,
    field_id: uuid.UUID,
    body: FieldReview,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> FieldOut:
    field, document_type = review.review_field(
        session, principal, document_id, field_id, action=body.action, value=body.value,
        comment=body.comment,
    )
    return FieldOut.of(field, document_type)


@router.post("/documents/{document_id}/review/classification", response_model=DocumentOut)
def reclassify(
    document_id: uuid.UUID,
    body: Reclassify,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> DocumentOut:
    document = review.reclassify(
        session,
        principal,
        document_id,
        body.document_type,
        body.comment,
        expected_run_id=body.expected_run_id,
        expected_updated_at=body.expected_updated_at,
    )
    return DocumentOut.model_validate(document)


@router.post("/documents/{document_id}/review/approve", response_model=ApprovedOut)
def approve(
    document_id: uuid.UUID,
    body: Approve,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> ApprovedOut:
    return ApprovedOut.model_validate(
        review.approve(
            session,
            principal,
            document_id,
            body.comment,
            expected_run_id=body.expected_run_id,
            expected_updated_at=body.expected_updated_at,
        )
    )


@router.post("/documents/{document_id}/review/reject", response_model=DocumentOut)
def reject(
    document_id: uuid.UUID,
    body: Reject,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> DocumentOut:
    return DocumentOut.model_validate(
        review.reject(
            session,
            principal,
            document_id,
            body.reason,
            expected_run_id=body.expected_run_id,
            expected_updated_at=body.expected_updated_at,
        )
    )

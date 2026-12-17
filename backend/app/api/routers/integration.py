"""Versioned integration API for downstream systems.

Only human-approved results are exposed. The response schema is versioned
(`schema_version`) independently of the internal data model.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_principal, get_db
from app.api.schemas import IntegrationChange, IntegrationChangeList, IntegrationResult, IntegrationResultList
from app.audit import service as audit
from app.identity.policy import Principal
from app.workflows import queries

router = APIRouter(prefix="/integration/v1", tags=["integration"])


def _to_out(result, document) -> IntegrationResult:
    return IntegrationResult(
        document_id=document.id,
        external_filename=document.filename,
        access_group=document.access_group,
        document_type=result.document_type,
        schema_version=result.schema_version,
        fields=result.fields,
        approved_at=result.created_at,
        approval_mode=result.approval_mode,
        provenance={
            k: result.provenance.get(k)
            for k in ("model_name", "model_version", "dataset_version", "ruleset_version",
                      "type_corrected", "run_id")
        },
    )


@router.get("/results", response_model=IntegrationResultList)
def list_results(
    since: datetime | None = Query(default=None, description="Return results approved after this"),
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> IntegrationResultList:
    rows = queries.approved_results(session, principal, since=since, limit=limit)
    items = [_to_out(r, d) for r, d in rows]
    if items:
        audit.record(
            session, principal.actor, "results.export", "approved_result", None,
            details={"count": len(items), "since": since.isoformat() if since else None},
        )
        session.commit()
    return IntegrationResultList(items=items, next_since=items[-1].approved_at if items else since)


@router.get("/changes", response_model=IntegrationChangeList)
def list_changes(
    after: int = Query(default=0, ge=0, le=2**63 - 1,
                       description="Return changes after this number: the last answer's `next_after`, or 0"),
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> IntegrationChangeList:
    """Approved and withdrawn results, in order. Each document appears once, with its latest
    change. Store the result of an `approved` change in place of an earlier copy, stop using
    the copy of a `withdrawn` one, and continue with `next_after`."""
    rows, has_more = queries.result_changes(session, principal, after=after, limit=limit)
    items = [
        IntegrationChange(
            change=change.change, type=change.kind, document_id=change.document_id,
            changed_at=change.changed_at, reason=change.reason,
            result=_to_out(result, document) if result else None,
        )
        for change, document, result in rows
    ]
    next_after = items[-1].change if items else after
    if items:
        audit.record(
            session, principal.actor, "results.export", "result_change", None,
            details={"count": len(items), "after": after, "next_after": next_after,
                     "withdrawn": sum(item.type == "withdrawn" for item in items)},
        )
        session.commit()
    return IntegrationChangeList(items=items, next_after=next_after, has_more=has_more)


@router.get("/documents/{document_id}/result", response_model=IntegrationResult)
def get_result(
    document_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> IntegrationResult:
    result, document = queries.approved_result(session, principal, document_id)
    audit.record(session, principal.actor, "results.export", "document", document.id)
    session.commit()
    return _to_out(result, document)

"""Versioned integration API for downstream systems.

Only human-approved results are exposed. The response schema is versioned
(`schema_version`) independently of the internal data model.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_principal
from app.api.schemas import IntegrationResult, IntegrationResultList
from app.audit import service as audit
from app.core.db import get_db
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
    audit.record(
        session, principal.actor, "results.export", "approved_result", None,
        details={"count": len(items), "since": since.isoformat() if since else None},
    )
    session.commit()
    return IntegrationResultList(items=items, next_since=items[-1].approved_at if items else since)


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

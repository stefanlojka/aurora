from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import requires
from app.api.schemas import ModelVersionDetail, ModelVersionOut
from app.core.db import get_db
from app.identity.policy import Permission, Principal
from app.mlops import service as registry

router = APIRouter(prefix="/models", tags=["ml"])


def _out(schema, mv):
    """`quality_gates` is the current check (`registry.gate_status`), not the package's own
    verdict, which stays in it as `recorded_passed`."""
    return schema.model_validate(mv).model_copy(update={"quality_gates": registry.gate_status(mv)})


@router.get("", response_model=list[ModelVersionOut])
def list_models(
    name: str | None = None,
    _: Principal = Depends(requires(Permission.MODELS_READ)),
    session: Session = Depends(get_db),
) -> list[ModelVersionOut]:
    return [_out(ModelVersionOut, m) for m in registry.list_versions(session, name)]


@router.get("/{version_id}", response_model=ModelVersionDetail)
def get_model(
    version_id: uuid.UUID,
    _: Principal = Depends(requires(Permission.MODELS_READ)),
    session: Session = Depends(get_db),
) -> ModelVersionDetail:
    return _out(ModelVersionDetail, registry.get_version(session, version_id))


@router.post("/{version_id}/promote", response_model=ModelVersionOut)
def promote(
    version_id: uuid.UUID,
    principal: Principal = Depends(requires(Permission.MODELS_MANAGE)),
    session: Session = Depends(get_db),
) -> ModelVersionOut:
    """Promote a candidate to production. Refused unless it passes the current quality gates."""
    mv = registry.promote(session, principal.actor, version_id)
    session.commit()
    return _out(ModelVersionOut, mv)


@router.post("/rollback/{name}", response_model=ModelVersionOut)
def rollback(
    name: str,
    principal: Principal = Depends(requires(Permission.MODELS_MANAGE)),
    session: Session = Depends(get_db),
) -> ModelVersionOut:
    """Re-activate the previously promoted version of a model."""
    mv = registry.rollback(session, principal.actor, name)
    session.commit()
    return _out(ModelVersionOut, mv)

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_principal, get_db, requires, settings_dep
from app.api.schemas import (
    MAX_OFFSET,
    ApiKeyCreate,
    ApiKeyInfo,
    ApiKeyOut,
    AuditEventOut,
    CompanyAccount,
    DocumentOut,
    FailedRunOut,
    RunOut,
    StageOut,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.audit import service as audit
from app.core.config import Settings
from app.core.errors import ValidationFailed
from app.identity import service as identity
from app.identity.models import Role
from app.identity.policy import Permission, Principal
from app.workflows import queries
from app.workflows.schemas import DOCUMENT_TYPES, SCHEMA_VERSION
from app.workflows.validation import RULESET_VERSION

router = APIRouter(prefix="/admin", tags=["administration"])


def _role(value: str) -> Role:
    try:
        return Role(value)
    except ValueError as exc:
        raise ValidationFailed("Unknown role", allowed=[r.value for r in Role]) from exc


@router.get("/users", response_model=list[UserOut])
def list_users(
    _: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> list[UserOut]:
    users = identity.list_users(session)
    locks = identity.account_locks(session, settings, [u.email for u in users])
    return [UserOut.model_validate(u).model_copy(update={"locked_until": locks.get(u.email)}) for u in users]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreate,
    principal: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> UserOut:
    user = identity.create_user(
        session,
        principal.actor,
        email=body.email,
        display_name=body.display_name,
        role=_role(body.role),
        access_groups=body.access_groups,
        password=body.password,
        password_required=not settings.oidc_issuer,
    )
    session.commit()
    return UserOut.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    principal: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
) -> UserOut:
    role = _role(body.role) if body.role is not None else None
    if user_id == principal.id and (role not in {None, principal.role} or body.is_active is False):
        raise ValidationFailed("Administrators cannot demote or deactivate themselves")
    user = identity.update_user(
        session,
        principal.actor,
        user_id,
        role=role,
        access_groups=body.access_groups,
        is_active=body.is_active,
    )
    session.commit()
    return UserOut.model_validate(user)


@router.post("/users/{user_id}/unlock", response_model=UserOut)
def unlock_user(
    user_id: uuid.UUID,
    principal: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> UserOut:
    """Lift a sign-in lock before it expires."""
    user = identity.unlock(session, settings, principal.actor, user_id)
    session.commit()
    return UserOut.model_validate(user)


@router.post("/users/{user_id}/revoke-sessions", response_model=UserOut)
def revoke_sessions(
    user_id: uuid.UUID,
    principal: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
) -> UserOut:
    """End every session of the user: their access tokens stop working at once."""
    user = identity.revoke_sessions(session, principal.actor, user_id)
    session.commit()
    return UserOut.model_validate(user)


@router.post("/users/{user_id}/company-account", response_model=UserOut)
def set_company_account(
    user_id: uuid.UUID,
    body: CompanyAccount,
    principal: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> UserOut:
    """Connect the user with a company account, or disconnect them. Ends their sessions."""
    user = identity.set_company_account(session, settings, principal.actor, user_id, body.subject)
    session.commit()
    return UserOut.model_validate(user)


@router.post("/users/{user_id}/api-keys", response_model=ApiKeyOut, status_code=201)
def create_api_key(
    user_id: uuid.UUID,
    body: ApiKeyCreate,
    principal: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
) -> ApiKeyOut:
    key = identity.create_api_key(session, principal.actor, user_id, body.name)
    session.commit()
    return ApiKeyOut(api_key=key)


@router.get("/users/{user_id}/api-keys", response_model=list[ApiKeyInfo])
def list_api_keys(
    user_id: uuid.UUID,
    _: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
) -> list[ApiKeyInfo]:
    """The client's keys, newest first, the revoked ones too."""
    return [ApiKeyInfo.model_validate(k) for k in identity.list_api_keys(session, user_id)]


@router.post("/api-keys/{key_id}/revoke", response_model=ApiKeyInfo)
def revoke_api_key(
    key_id: uuid.UUID,
    principal: Principal = Depends(requires(Permission.USERS_MANAGE)),
    session: Session = Depends(get_db),
) -> ApiKeyInfo:
    """Stop accepting one key, at once and for good. The client's other keys go on working."""
    key = identity.revoke_api_key(session, principal.actor, key_id)
    session.commit()
    return ApiKeyInfo.model_validate(key)


@router.get("/audit-events", response_model=list[AuditEventOut])
def audit_events(
    resource_type: str | None = None,
    resource_id: str | None = None,
    action: str | None = None,
    since: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=MAX_OFFSET),
    _: Principal = Depends(requires(Permission.AUDIT_READ)),
    session: Session = Depends(get_db),
) -> list[AuditEventOut]:
    events = audit.query(
        session, resource_type=resource_type, resource_id=resource_id, action=action, since=since,
        limit=limit, offset=offset,
    )
    return [AuditEventOut.model_validate(e) for e in events]


@router.get("/failed-runs", response_model=list[FailedRunOut])
def failed_runs(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_db)
) -> list[FailedRunOut]:
    """Dead-letter view: documents whose processing failed terminally."""
    return [
        FailedRunOut(
            document=DocumentOut.model_validate(i["document"]),
            run=RunOut.model_validate(i["run"]),
            stages=[StageOut.model_validate(s) for s in i["stages"]],
        )
        for i in queries.failed_runs(session, principal)
    ]


@router.get("/config")
def effective_config(
    _: Principal = Depends(requires(Permission.OPERATIONS_MANAGE)),
    settings: Settings = Depends(settings_dep),
) -> dict:
    """Non-secret effective configuration relevant to governance."""
    return {
        "profile": settings.profile,
        "stage_max_attempts": settings.stage_max_attempts,
        "stage_lease_seconds": settings.stage_lease_seconds,
        "classification_threshold_override": settings.classification_threshold_override,
        "field_threshold_override": settings.field_threshold_override,
        "date_order": settings.date_order,
        "own_names": settings.own_name_list,
        "ocr_second_language": settings.ocr_second_language,
        "ocr_check_text_layers": settings.ocr_check_text_layers,
        "language_model": {
            "service": settings.llm_service, "model": settings.llm_model, "external": settings.llm_external,
            "groups": settings.llm_group_list} if settings.llm_url else None,
        "auto_approve_straight_through": settings.auto_approve_straight_through,
        "max_upload_bytes": settings.max_upload_bytes,
        "max_pdf_pages": settings.max_pdf_pages,
        "retention_days": settings.retention_days,
        "login_max_failures_per_account": settings.login_max_failures_per_account,
        "login_max_failures_per_address": settings.login_max_failures_per_address,
        "login_failure_window_minutes": settings.login_failure_window_minutes,
        "login_lockout_minutes": settings.login_lockout_minutes,
        "ruleset_version": RULESET_VERSION,
        "schema_version": SCHEMA_VERSION,
        "document_types": {k: [f.__dict__ for f in v] for k, v in DOCUMENT_TYPES.items()},
    }

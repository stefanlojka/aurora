from __future__ import annotations

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import Forbidden, Unauthenticated
from app.core.queue import CeleryDispatcher, Dispatcher
from app.core.storage import ObjectStorage, get_storage
from app.identity import service as identity
from app.identity.policy import Permission, Principal


def settings_dep() -> Settings:
    return get_settings()


def storage_dep() -> ObjectStorage:
    return get_storage()


def dispatcher_dep() -> Dispatcher:
    return CeleryDispatcher()


def current_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> Principal:
    if x_api_key:
        principal = identity.principal_from_api_key(session, x_api_key)
    elif authorization and authorization.lower().startswith("bearer "):
        principal = identity.principal_from_token(session, settings, authorization[7:].strip())
    else:
        raise Unauthenticated("Authentication required")
    request.state.principal_id = str(principal.id)
    return principal


def requires(permission: Permission):
    def checker(principal: Principal = Depends(current_principal)) -> Principal:
        if not principal.has(permission):
            raise Forbidden("Missing permission", permission=permission.value)
        return principal

    return checker

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_principal, settings_dep
from app.api.schemas import MeOut, TokenRequest, TokenResponse
from app.core.config import Settings
from app.core.db import get_db
from app.identity import service as identity
from app.identity.models import User
from app.identity.policy import ROLE_PERMISSIONS, Principal

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/token", response_model=TokenResponse)
def login(
    body: TokenRequest,
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    _, token, ttl = identity.authenticate_password(session, settings, body.email, body.password)
    return TokenResponse(access_token=token, expires_in=ttl)


@router.get("/me", response_model=MeOut)
def me(principal: Principal = Depends(current_principal), session: Session = Depends(get_db)):
    user = session.get(User, principal.id)
    return MeOut(
        **{k: getattr(user, k) for k in ("id", "email", "display_name", "role", "access_groups",
                                         "is_active", "created_at")},
        permissions=sorted(p.value for p in ROLE_PERMISSIONS[principal.role]),
    )

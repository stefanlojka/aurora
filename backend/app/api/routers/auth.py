from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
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
    request: Request,
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    # Behind nginx this is the address nginx saw: it overwrites X-Forwarded-For.
    address = request.client.host if request.client else None
    _, token, ttl = identity.authenticate_password(session, settings, body.email, body.password, address)
    return TokenResponse(access_token=token, expires_in=ttl)


@router.post("/logout", status_code=204)
def logout(principal: Principal = Depends(current_principal), session: Session = Depends(get_db)) -> Response:
    """End this session (this access token). The user's other sessions go on."""
    identity.sign_out(session, principal)
    session.commit()
    return Response(status_code=204)


@router.post("/logout-everywhere", status_code=204)
def logout_everywhere(
    principal: Principal = Depends(current_principal), session: Session = Depends(get_db)
) -> Response:
    """End every session of the signed-in user (all their access tokens)."""
    identity.sign_out_everywhere(session, principal)
    session.commit()
    return Response(status_code=204)


@router.get("/me", response_model=MeOut)
def me(principal: Principal = Depends(current_principal), session: Session = Depends(get_db)):
    user = session.get(User, principal.id)
    return MeOut(
        **{k: getattr(user, k) for k in ("id", "email", "display_name", "role", "access_groups",
                                         "is_active", "created_at")},
        permissions=sorted(p.value for p in ROLE_PERMISSIONS[principal.role]),
    )

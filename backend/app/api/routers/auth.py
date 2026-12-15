from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import current_principal, get_db, password_turn, settings_dep
from app.api.schemas import (
    CompanySignInFinish,
    CompanySignInStart,
    MeOut,
    SignInOptions,
    TokenRequest,
    TokenResponse,
)
from app.core.config import Settings
from app.core.errors import NotFound
from app.identity import oidc
from app.identity import service as identity
from app.identity.models import User
from app.identity.policy import ROLE_PERMISSIONS, Principal

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/token", response_model=TokenResponse)
def login(
    body: TokenRequest,
    request: Request,
    _turn: None = Depends(password_turn),  # before the session's
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    # Behind nginx this is the address nginx saw: it overwrites X-Forwarded-For.
    address = request.client.host if request.client else None
    _, token, ttl = identity.authenticate_password(session, settings, body.email, body.password, address)
    return TokenResponse(access_token=token, expires_in=ttl)


@router.get("/options", response_model=SignInOptions)
def sign_in_options(settings: Settings = Depends(settings_dep)) -> SignInOptions:
    """The ways to sign in, for the sign-in page."""
    return SignInOptions(password=settings.password_sign_in, company=bool(settings.oidc_issuer))


def company_sign_in(settings: Settings = Depends(settings_dep)) -> Settings:
    if not settings.oidc_issuer:
        raise NotFound("Signing in with a company account isn't set up")
    return settings


def _cookie(settings: Settings) -> dict:
    """Only this browser's own requests to these two addresses carry it, and no script can read it."""
    return {"key": oidc.COOKIE, "path": "/api/v1/auth/oidc", "httponly": True, "samesite": "strict",
            "secure": settings.oidc_redirect_url.lower().startswith("https://")}


@router.post("/oidc/start", response_model=CompanySignInStart)
def start_company_sign_in(
    response: Response, settings: Settings = Depends(company_sign_in)
) -> CompanySignInStart:
    """Where to send the browser to sign in with the company account."""
    begun = oidc.start(settings)
    response.set_cookie(value=begun.cookie, max_age=oidc.COOKIE_SECONDS, **_cookie(settings))
    return CompanySignInStart(url=begun.url)


def company_identity(
    body: CompanySignInFinish,
    settings: Settings = Depends(company_sign_in),
    cookie: str | None = Cookie(default=None, alias=oidc.COOKIE),
) -> oidc.CompanyIdentity:
    return oidc.finish(settings, cookie, body.code, body.state)


@router.post("/oidc/finish", response_model=TokenResponse)
def finish_company_sign_in(
    response: Response,
    # Before get_db: waiting for the provider must not take a database connection or a turn.
    who: oidc.CompanyIdentity = Depends(company_identity),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    """Exchange the one-time code the browser came back with for an access token."""
    _, token, ttl = identity.authenticate_company(session, settings, who)
    response.delete_cookie(**_cookie(settings))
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
                                         "is_active", "created_at", "company_account")},
        permissions=sorted(p.value for p in ROLE_PERMISSIONS[principal.role]),
    )

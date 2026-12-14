"""Signing in with a company account (OpenID Connect, docs/security/company-sign-in.md).

The company's provider checks who somebody is. This module sends the browser there (`start`) and
turns the one-time code it comes back with into a checked identity (`finish`). Which AURORA user
that is, and what they may do, is decided in `identity.service`.

Nothing is stored on the server in between: what `finish` needs is in an encrypted cookie.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import logging
import secrets
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import quote_plus, urlencode

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings, is_safe_url
from app.core.errors import ProviderUnavailable, Unauthenticated
from app.identity.security import CLOCK_TOLERANCE

log = logging.getLogger(__name__)

COOKIE = "aurora_oidc"
COOKIE_SECONDS = 600  # how long a person may take at the provider
TIMEOUT_SECONDS = 5
# Sign-ins that may talk to the provider at once. When it hangs, the API's other threads (40 in
# all) go on answering everybody who is signed in.
MAX_AT_ONCE = 10
MAX_ANSWER_BYTES = 1024 * 1024
# Signatures made with the provider's private key. Never HS256 (its key would be the client
# secret) and never `none`.
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]


@dataclass(frozen=True)
class CompanyIdentity:
    """Who the provider says is signing in."""

    issuer: str
    subject: str  # the person's permanent id there
    verified_email: str | None


@dataclass(frozen=True)
class Start:
    url: str  # where the browser goes
    cookie: str


def _refused(reason: str) -> Unauthenticated:
    """The reason is for the log; the person can only try again."""
    log.warning("company sign-in refused", extra={"reason": reason})
    return Unauthenticated("Signing in with the company account didn't work. Try again.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the client secret to another address."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _ask(request: urllib.request.Request) -> dict:
    """The provider's JSON answer. Raises HTTPError when it refuses."""
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            answer = json.loads(response.read(MAX_ANSWER_BYTES))
    except urllib.error.HTTPError:
        raise
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise _unavailable(exc) from exc
    if not isinstance(answer, dict):
        raise _unavailable("no JSON object")
    return answer


def _unavailable(reason: object) -> ProviderUnavailable:
    log.error("sign-in provider unavailable", extra={"reason": str(reason)[:300]})
    return ProviderUnavailable("The company's sign-in can't be reached. Try again in a moment.")


_places = threading.BoundedSemaphore(MAX_AT_ONCE)


@contextmanager
def _place() -> Iterator[None]:
    if not _places.acquire(blocking=False):
        raise _unavailable("too many sign-ins are waiting for it")
    try:
        yield
    finally:
        _places.release()


class _Provider:
    """The provider's addresses and keys, read once from its description."""

    def __init__(self, issuer: str) -> None:
        url = issuer.rstrip("/") + "/.well-known/openid-configuration"
        try:
            found = _ask(urllib.request.Request(url, headers={"Accept": "application/json"}))  # noqa: S310
        except urllib.error.HTTPError as exc:
            raise _unavailable(f"{url}: {exc.code}") from exc
        if found.get("issuer") != issuer:
            raise _unavailable(f"{url} describes another issuer")
        try:
            self.authorization, self.token, keys = (
                found[name] for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"))
        except KeyError as exc:
            raise _unavailable(f"{url} lacks {exc}") from exc
        if not all(isinstance(u, str) and is_safe_url(u) for u in (self.authorization, self.token, keys)):
            raise _unavailable(f"{url} names an address without HTTPS")
        methods = found.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        self.secret_in_body = "client_secret_basic" not in methods
        self.keys = jwt.PyJWKClient(keys, timeout=TIMEOUT_SECONDS)


@lru_cache(maxsize=4)
def _provider(issuer: str) -> _Provider:
    """Kept until the API restarts; a failed attempt isn't. Its keys are read again when they change."""
    return _Provider(issuer)


def _box(settings: Settings) -> Fernet:
    key = hashlib.sha256(b"aurora-company-sign-in:" + settings.signing_secret().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def start(settings: Settings) -> Start:
    with _place():
        provider = _provider(settings.oidc_issuer)
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": settings.oidc_redirect_url,
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if settings.oidc_required_acr:
        query["acr_values"] = settings.oidc_required_acr
    cookie = _box(settings).encrypt(json.dumps([state, nonce, verifier]).encode()).decode()
    joint = "&" if "?" in provider.authorization else "?"
    return Start(url=provider.authorization + joint + urlencode(query), cookie=cookie)


def finish(settings: Settings, cookie: str | None, code: str, state: str) -> CompanyIdentity:
    try:
        content = _box(settings).decrypt((cookie or "").encode(), ttl=COOKIE_SECONDS)
        expected_state, nonce, verifier = json.loads(content)
    except InvalidToken as exc:
        raise _refused("no valid cookie") from exc
    if not hmac.compare_digest(state.encode(), expected_state.encode()):
        raise _refused("state of another sign-in")
    with _place():
        provider = _provider(settings.oidc_issuer)
        token = _id_token(settings, provider, code, verifier)
        claims = _claims(settings, provider, token, nonce)
    return _identity(settings, claims)


def _id_token(settings: Settings, provider: _Provider, code: str, verifier: str) -> str:
    body = {"grant_type": "authorization_code", "code": code,
            "redirect_uri": settings.oidc_redirect_url, "code_verifier": verifier}
    headers = {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
    if provider.secret_in_body:
        body |= {"client_id": settings.oidc_client_id, "client_secret": settings.oidc_client_secret}
    else:
        pair = f"{quote_plus(settings.oidc_client_id)}:{quote_plus(settings.oidc_client_secret)}"
        headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
    request = urllib.request.Request(  # noqa: S310 - the address is checked in _Provider
        provider.token, data=urlencode(body).encode(), headers=headers, method="POST")
    try:
        token = _ask(request).get("id_token")
    except urllib.error.HTTPError as exc:
        if exc.code >= 500:
            raise _unavailable(f"token endpoint: {exc.code}") from exc
        # A used or expired code, or a wrong client secret.
        raise _refused(f"the provider refused the code ({exc.code})") from exc
    if not isinstance(token, str):
        raise _refused("no ID token in the answer")
    return token


def _claims(settings: Settings, provider: _Provider, token: str, nonce: str) -> dict:
    try:
        key = provider.keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key, algorithms=ALGORITHMS, issuer=settings.oidc_issuer,
            audience=settings.oidc_client_id, leeway=CLOCK_TOLERANCE,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]},
        )
    except jwt.PyJWKClientConnectionError as exc:
        raise _unavailable(exc) from exc
    except jwt.PyJWTError as exc:
        raise _refused(f"ID token: {exc}") from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:  # reading the keys
        raise _unavailable(exc) from exc
    if not hmac.compare_digest(str(claims["nonce"]).encode(), nonce.encode()):
        raise _refused("ID token of another sign-in")
    # Issued to several clients: this one must be the one that asked for it.
    if claims.get("azp", settings.oidc_client_id) != settings.oidc_client_id or (
            isinstance(claims["aud"], list) and len(claims["aud"]) > 1 and "azp" not in claims):
        raise _refused("ID token for another client")
    if settings.oidc_required_acr and claims.get("acr") != settings.oidc_required_acr:
        raise _refused("signed in without the required level (acr)")
    return claims


def _identity(settings: Settings, claims: dict) -> CompanyIdentity:
    subject = claims.get(settings.oidc_subject_claim)
    if not isinstance(subject, str) or not 0 < len(subject) <= 255 or not subject.isprintable():
        raise _refused(f"no usable {settings.oidc_subject_claim} in the ID token")
    email = claims.get("email")
    verified = claims.get("email_verified") is True and isinstance(email, str)
    return CompanyIdentity(issuer=settings.oidc_issuer, subject=subject,
                           verified_email=email.lower().strip() if verified else None)

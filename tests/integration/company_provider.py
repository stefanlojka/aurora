"""A small sign-in provider (OpenID Connect) on this machine, for tests.

It behaves correctly unless a test changes `claims`, `key` or an answer: the wrong tokens that
AURORA must refuse can't be ordered from a real provider.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote_plus, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

CLIENT, SECRET = "aurora-test", "a secret: 100%+"


class CompanyProvider:
    def __init__(self) -> None:
        self.key = self.published_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.algorithm = "RS256"
        self.codes: dict[str, dict] = {}  # code -> the browser's request and the claims
        self.description: dict = {}  # changes to the discovery document
        self.status: dict[str, int] = {}  # path -> answer with this status instead
        self.raw: dict[str, bytes] = {}  # path -> exactly these bytes instead
        self.requests: list[str] = []
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                provider._answer(self, None)

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                provider._answer(self, {k: v[0] for k, v in parse_qs(body).items()})

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = f"http://127.0.0.1:{self._server.server_port}/realms/company"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def sign_in(self, url: str, **claims: object) -> tuple[str, str]:
        """What a person does in the browser. Returns the code and the state it comes back with."""
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert url.startswith(f"{self.issuer}/auth?")
        assert (query["response_type"], query["client_id"], query["code_challenge_method"]) == (
            "code", CLIENT, "S256")
        now = int(time.time())
        person = {"iss": self.issuer, "aud": CLIENT, "iat": now, "exp": now + 60, "nonce": query["nonce"],
                  "sub": "person-1", "email": "finance@aurora.example", "email_verified": True}
        code = secrets.token_urlsafe(8)
        self.codes[code] = {"query": query, "claims": {
            k: v for k, v in (person | claims).items() if v is not None}}
        return code, query["state"]

    def _answer(self, request: BaseHTTPRequestHandler, form: dict | None) -> None:
        path = request.path.removeprefix("/realms/company")
        self.requests.append(path)
        status, answer = 200, {}
        if path in self.status:
            status = self.status[path]
        elif path == "/.well-known/openid-configuration":
            answer = {"issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/auth",
                      "token_endpoint": f"{self.issuer}/token", "jwks_uri": f"{self.issuer}/keys"}
            answer |= self.description
        elif path == "/keys":
            public = jwt.algorithms.RSAAlgorithm.to_jwk(self.published_key.public_key(), as_dict=True)
            answer = {"keys": [public | {"kid": "1", "use": "sig", "alg": "RS256"}]}
        elif path == "/token" and form is not None:
            status, answer = self._token(request.headers.get("Authorization"), form)
        else:
            status = 404
        request.send_response(status)
        if status == 302:
            request.send_header("Location", f"{self.issuer}/elsewhere")
        request.send_header("Content-Type", "application/json")
        request.end_headers()
        request.wfile.write(self.raw.get(path, json.dumps(answer).encode()))

    def _token(self, authorization: str | None, form: dict) -> tuple[int, dict]:
        if authorization:
            name, secret = base64.b64decode(authorization.removeprefix("Basic ")).decode().split(":")
            client = unquote_plus(name), unquote_plus(secret)
        else:
            client = form.get("client_id"), form.get("client_secret")
        if client != (CLIENT, SECRET):
            return 401, {"error": "invalid_client"}
        asked = self.codes.pop(form["code"], None)  # each code works once
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
        if (not asked or form["redirect_uri"] != asked["query"]["redirect_uri"]
                or challenge.rstrip(b"=").decode() != asked["query"]["code_challenge"]):
            return 400, {"error": "invalid_grant"}
        key = SECRET if self.algorithm.startswith("HS") else None if self.algorithm == "none" else self.key
        token = jwt.encode(asked["claims"], key, algorithm=self.algorithm, headers={"kid": "1"})
        return 200, {"id_token": token, "access_token": "unused", "token_type": "Bearer"}

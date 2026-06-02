"""Mock OIDC provider — Discovery + JWKS + authorize + token only.

Intentionally tiny. The real OIDC test matrix (Authentik / Keycloak / Okta /
Azure / Google) is provider-agnostic in `web/` because the OIDC client speaks
only Discovery + JWKS. This mock satisfies the same contract for dev / CI.

NOT production-grade. The RSA keypair is generated at startup in-memory; codes
are stored in a dict; there is no replay protection beyond single-use.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

app = FastAPI(title="claude-fleet-observability — mock-oidc (M2)")

ISSUER = os.environ.get("MOCK_OIDC_ISSUER", "http://mock-oidc:8080")
CLIENT_ID = os.environ.get("MOCK_OIDC_CLIENT_ID", "cfo-web")
CLIENT_SECRET = os.environ.get("MOCK_OIDC_CLIENT_SECRET", "cfo-web-secret")
USERS: list[dict[str, Any]] = json.loads(os.environ.get("MOCK_OIDC_USERS_JSON", "[]"))

_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUBLIC_KEY = _PRIVATE_KEY.public_key()
_KID = uuid.uuid4().hex

_CODES: dict[str, dict[str, Any]] = {}


def _b64url_uint(n: int) -> str:
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _jwk() -> dict[str, str]:
    nums = _PUBLIC_KEY.public_numbers()
    return {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": _KID,
        "n": _b64url_uint(nums.n),
        "e": _b64url_uint(nums.e),
    }


@app.get("/.well-known/openid-configuration")
def discovery() -> dict[str, Any]:
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/jwks.json",
        "response_types_supported": ["code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "scopes_supported": ["openid", "email", "profile"],
        "token_endpoint_auth_methods_supported": ["client_secret_post"],
    }


@app.get("/jwks.json")
def jwks() -> dict[str, list[dict[str, str]]]:
    return {"keys": [_jwk()]}


def _select_user(hint: str | None) -> dict[str, Any]:
    if not USERS:
        raise HTTPException(500, "no MOCK_OIDC_USERS_JSON configured")
    if hint:
        for u in USERS:
            if u.get("sub") == hint or u.get("email") == hint:
                return u
    return USERS[0]


@app.get("/authorize")
def authorize(request: Request) -> RedirectResponse:
    q = request.query_params
    if q.get("response_type") != "code":
        raise HTTPException(400, "response_type must be code")
    redirect_uri = q.get("redirect_uri")
    state = q.get("state", "")
    if not redirect_uri:
        raise HTTPException(400, "redirect_uri required")
    user = _select_user(q.get("login_hint"))
    code = secrets.token_urlsafe(24)
    _CODES[code] = {
        "user": user,
        "client_id": q.get("client_id"),
        "redirect_uri": redirect_uri,
        "code_challenge": q.get("code_challenge"),
        "code_challenge_method": q.get("code_challenge_method"),
        "issued_at": time.time(),
    }
    sep = "&" if "?" in redirect_uri else "?"
    location = f"{redirect_uri}{sep}code={code}&state={state}"
    return RedirectResponse(url=location, status_code=302)


@app.post("/token")
def token(
    grant_type: str = Form(...),
    code: str = Form(...),
    redirect_uri: str = Form(...),
    client_id: str = Form(...),
    client_secret: str = Form(...),
    code_verifier: str | None = Form(None),
) -> JSONResponse:
    if grant_type != "authorization_code":
        raise HTTPException(400, "grant_type must be authorization_code")
    if client_id != CLIENT_ID or client_secret != CLIENT_SECRET:
        raise HTTPException(401, "bad client credentials")
    record = _CODES.pop(code, None)
    if not record:
        raise HTTPException(400, "unknown or already-used code")
    if record["redirect_uri"] != redirect_uri:
        raise HTTPException(400, "redirect_uri mismatch")
    if record["client_id"] != client_id:
        raise HTTPException(400, "client_id mismatch")
    user = record["user"]

    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "sub": user["sub"],
        "aud": client_id,
        "iat": now,
        "exp": now + 600,
        "email": user.get("email"),
        "name": user.get("name"),
        "groups": user.get("groups", []),
    }
    for k in ("account_uuid", "enduser.id"):
        if k in user:
            claims[k] = user[k]

    pem = _PRIVATE_KEY.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    id_token = jwt.encode(claims, pem, algorithm="RS256", headers={"kid": _KID})
    return JSONResponse(
        {
            "access_token": secrets.token_urlsafe(32),
            "id_token": id_token,
            "token_type": "Bearer",
            "expires_in": 600,
        }
    )

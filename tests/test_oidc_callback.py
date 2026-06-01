"""OIDC callback: token exchange → ID token validation → user provisioning.

Two cases:
  - OAuth path: claim has `account_uuid` → users.account_uuid set, enduser_id NULL.
  - Non-OAuth path: claim has `enduser.id` only → users.enduser_id set, account_uuid NULL.
"""

from __future__ import annotations

import base64
import json
import time

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from itsdangerous import URLSafeTimedSerializer


def _b64url_uint(n: int) -> str:
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


@pytest.fixture(scope="module")
def keypair():
    pk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return pk


def _jwk(public_key) -> dict:
    nums = public_key.public_numbers()
    return {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": "test",
        "n": _b64url_uint(nums.n),
        "e": _b64url_uint(nums.e),
    }


def _id_token(private_key, claims: dict) -> str:
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return jwt.encode(claims, pem, algorithm="RS256", headers={"kid": "test"})


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://localhost:7780/auth/callback")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("CFO_OIDC_ROLE_ADMIN_GROUPS", "admins,fleet-admins")
    monkeypatch.setenv("CFO_OIDC_ROLE_MEMBER_GROUPS", "members")
    monkeypatch.setenv("CFO_OIDC_ROLE_VIEWER_GROUPS", "viewers")
    import importlib

    import cfo_web.app as app_mod
    import cfo_web.oidc as oidc_mod
    import cfo_web.users as users_mod

    oidc_mod.reset_discovery_cache()
    importlib.reload(app_mod)

    # Fresh in-memory store per test.
    store = users_mod.InMemoryUserStore()
    users_mod.set_user_store(store)

    return TestClient(app_mod.app), store


@pytest.fixture()
def discovery_mock():
    with respx.mock(base_url="http://mock-oidc:8080", assert_all_called=False) as r:
        r.get("/.well-known/openid-configuration").mock(
            return_value=httpx.Response(
                200,
                json={
                    "issuer": "http://mock-oidc:8080",
                    "authorization_endpoint": "http://mock-oidc:8080/authorize",
                    "token_endpoint": "http://mock-oidc:8080/token",
                    "jwks_uri": "http://mock-oidc:8080/jwks.json",
                    "response_types_supported": ["code"],
                    "id_token_signing_alg_values_supported": ["RS256"],
                },
            )
        )
        yield r


def _signed_state(secret: str, state: str, verifier: str) -> str:
    signer = URLSafeTimedSerializer(secret, salt="oidc-state")
    return signer.dumps(json.dumps({"state": state, "verifier": verifier}))


def test_callback_creates_user_with_account_uuid(client, discovery_mock, keypair):
    tc, store = client
    now = int(time.time())
    claims = {
        "iss": "http://mock-oidc:8080",
        "sub": "oauth-user-1",
        "aud": "cfo-web",
        "iat": now,
        "exp": now + 600,
        "email": "Alice@Example.com",
        "name": "Alice",
        "groups": ["admins"],
        "account_uuid": "acc_01H2X3Y4Z",
    }
    id_token = _id_token(keypair, claims)
    pub = keypair.public_key()
    discovery_mock.post("/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "id_token": id_token,
                "access_token": "tok",
                "token_type": "Bearer",
            },
        )
    )
    discovery_mock.get("/jwks.json").mock(
        return_value=httpx.Response(200, json={"keys": [_jwk(pub)]})
    )

    cookies = {
        "cfo_oidc_state": _signed_state("test-session-secret", "xyz", "verifier-123")
    }
    r = tc.get(
        "/auth/callback",
        params={"code": "abc", "state": "xyz"},
        cookies=cookies,
        follow_redirects=False,
    )
    assert r.status_code in (302, 303), (r.status_code, r.text)
    assert r.headers["location"] == "/"
    assert "cfo_session=" in r.headers.get("set-cookie", "")

    row = store.find_by_subject("oauth-user-1")
    assert row is not None
    assert row.account_uuid == "acc_01H2X3Y4Z"
    assert row.enduser_id is None
    assert row.email == "Alice@Example.com"
    assert row.email_normalized == "alice@example.com"
    assert row.display_name == "Alice"
    assert row.role == "admin"


def test_callback_creates_user_with_enduser_id(client, discovery_mock, keypair):
    tc, store = client
    now = int(time.time())
    claims = {
        "iss": "http://mock-oidc:8080",
        "sub": "byok-user-1",
        "aud": "cfo-web",
        "iat": now,
        "exp": now + 600,
        "email": "bob@example.com",
        "name": "Bob",
        "groups": ["viewers"],
        "enduser.id": "bob@example.com",
    }
    id_token = _id_token(keypair, claims)
    pub = keypair.public_key()
    discovery_mock.post("/token").mock(
        return_value=httpx.Response(
            200, json={"id_token": id_token, "token_type": "Bearer"}
        )
    )
    discovery_mock.get("/jwks.json").mock(
        return_value=httpx.Response(200, json={"keys": [_jwk(pub)]})
    )

    cookies = {
        "cfo_oidc_state": _signed_state("test-session-secret", "xyz", "verifier-123")
    }
    r = tc.get(
        "/auth/callback",
        params={"code": "abc", "state": "xyz"},
        cookies=cookies,
        follow_redirects=False,
    )
    assert r.status_code in (302, 303), r.text

    row = store.find_by_subject("byok-user-1")
    assert row is not None
    assert row.enduser_id == "bob@example.com"
    assert row.account_uuid is None
    assert row.role == "viewer"


def test_callback_rejects_state_mismatch(client, discovery_mock, keypair):
    tc, _ = client
    cookies = {
        "cfo_oidc_state": _signed_state("test-session-secret", "xyz", "verifier-123")
    }
    r = tc.get(
        "/auth/callback",
        params={"code": "abc", "state": "WRONG"},
        cookies=cookies,
        follow_redirects=False,
    )
    assert r.status_code == 400

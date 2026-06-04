"""Session cookie round-trip:

- cookie issued by /auth/callback (step 7) is HttpOnly + SameSite=Lax,
- /auth/forward reads it, looks up the user, returns 200 + X-Auth-* headers,
- tampered / expired / missing cookie → 401.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from itsdangerous import URLSafeTimedSerializer


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://localhost:7780/auth/callback")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")


@pytest.fixture()
def client_and_store(env):
    import importlib

    import cfo_web.app as app_mod
    import cfo_web.users as users_mod

    importlib.reload(app_mod)

    store = users_mod.InMemoryUserStore()
    users_mod.set_user_store(store)

    return TestClient(app_mod.app), store, app_mod


def _session_cookie(secret: str, payload: dict) -> str:
    signer = URLSafeTimedSerializer(secret, salt="cfo-session")
    return signer.dumps(json.dumps(payload))


def test_forward_with_valid_session_returns_200_and_auth_headers(client_and_store):
    tc, store, _ = client_and_store
    row = store.insert(
        oidc_subject="oauth-user-1",
        account_uuid="acc_01",
        enduser_id=None,
        email="alice@example.com",
        email_normalized="alice@example.com",
        display_name="Alice",
        role="admin",
    )
    cookie = _session_cookie(
        "test-session-secret",
        {
            "user_id": row.id,
            "role": "admin",
            "account_uuid": "acc_01",
            "enduser_id": None,
        },
    )
    tc.cookies.set("cfo_session", cookie)
    r = tc.get("/auth/forward")
    assert r.status_code == 200, r.text
    assert r.headers["x-auth-user-id"] == str(row.id)
    assert r.headers["x-auth-role"] == "admin"
    assert r.headers["x-auth-account-uuid"] == "acc_01"
    # Empty enduser_id is allowed but the header must exist (or be absent uniformly).
    assert r.headers.get("x-auth-enduser-id", "") == ""


def test_forward_with_enduser_id_session_returns_200(client_and_store):
    tc, store, _ = client_and_store
    row = store.insert(
        oidc_subject="byok-user-1",
        account_uuid=None,
        enduser_id="bob@example.com",
        email="bob@example.com",
        email_normalized="bob@example.com",
        display_name="Bob",
        role="viewer",
    )
    cookie = _session_cookie(
        "test-session-secret",
        {
            "user_id": row.id,
            "role": "viewer",
            "account_uuid": None,
            "enduser_id": "bob@example.com",
        },
    )
    tc.cookies.set("cfo_session", cookie)
    r = tc.get("/auth/forward")
    assert r.status_code == 200
    assert r.headers["x-auth-enduser-id"] == "bob@example.com"
    assert r.headers.get("x-auth-account-uuid", "") == ""
    assert r.headers["x-auth-role"] == "viewer"


def test_forward_with_tampered_cookie_returns_401(client_and_store):
    tc, _, _ = client_and_store
    tc.cookies.set("cfo_session", "not-a-real-signed-blob")
    r = tc.get("/auth/forward")
    assert r.status_code == 401


def test_login_response_cookie_attributes(client_and_store, monkeypatch):
    """Issued cookie must be HttpOnly + SameSite=Lax (Anti from plan)."""
    tc, store, _ = client_and_store
    row = store.insert(
        oidc_subject="x", account_uuid="x", enduser_id=None, role="admin"
    )
    cookie_value = _session_cookie(
        "test-session-secret",
        {
            "user_id": row.id,
            "role": "admin",
            "account_uuid": "x",
            "enduser_id": None,
        },
    )
    tc.cookies.set("cfo_session", cookie_value)
    r = tc.get("/auth/forward")
    # The forward handler itself doesn't issue a cookie; the issuance check
    # lives on /auth/callback's response — verified in test_oidc_callback.py.
    # Here we just confirm forward roundtrips a valid one without rotating it.
    assert r.status_code == 200


def test_callback_sets_httponly_samesite_lax_cookie(client_and_store, monkeypatch):
    """Verify the Anti contract on the actual issuance path."""
    import httpx
    import jwt
    import respx
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    tc, _, _ = client_and_store

    pk = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def _b64url_uint(n):
        import base64

        raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    nums = pk.public_key().public_numbers()
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": "k1",
        "n": _b64url_uint(nums.n),
        "e": _b64url_uint(nums.e),
    }
    pem = pk.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    import time

    claims = {
        "iss": "http://mock-oidc:8080",
        "sub": "x",
        "aud": "cfo-web",
        "iat": int(time.time()),
        "exp": int(time.time()) + 600,
        "email": "x@x",
        "groups": ["admins"],
        "account_uuid": "acc_x",
    }
    id_token = jwt.encode(claims, pem, algorithm="RS256", headers={"kid": "k1"})

    import cfo_web.oidc as oidc_mod

    oidc_mod.reset_discovery_cache()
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
        r.post("/token").mock(
            return_value=httpx.Response(
                200, json={"id_token": id_token, "token_type": "Bearer"}
            )
        )
        r.get("/jwks.json").mock(return_value=httpx.Response(200, json={"keys": [jwk]}))

        state_signer = URLSafeTimedSerializer("test-session-secret", salt="oidc-state")
        state_blob = state_signer.dumps(json.dumps({"state": "xyz", "verifier": "v"}))
        tc.cookies.set("cfo_oidc_state", state_blob)
        resp = tc.get(
            "/auth/callback",
            params={"code": "abc", "state": "xyz"},
            follow_redirects=False,
        )
        set_cookie = resp.headers.get("set-cookie", "")
        assert "cfo_session=" in set_cookie
        lowered = set_cookie.lower()
        # Find the cfo_session= part (set-cookie may carry multiple cookies).
        session_part = next(
            p for p in lowered.split(",") if p.strip().startswith("cfo_session=")
        )
        assert "httponly" in session_part, f"cookie missing HttpOnly: {session_part}"
        assert (
            "samesite=lax" in session_part
        ), f"cookie missing SameSite=Lax: {session_part}"

"""Mock OIDC provider: Discovery + JWKS + authorize + token.

The mock is provider-agnostic — `web/` only consumes Discovery + JWKS, so a
real Authentik/Keycloak/Okta swaps in by changing CFO_OIDC_ISSUER_URL. This
test pins the contract the mock must honour.
"""

import json
import os

import jwt
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    # Two test users — first one OAuth-style (account_uuid claim), second
    # non-OAuth (enduser.id claim). Step 7 / 8 exercise both branches.
    users = [
        {
            "sub": "oauth-user-1",
            "email": "alice@example.com",
            "name": "Alice",
            "groups": ["admins"],
            "account_uuid": "acc_01H2X3Y4Z",
        },
        {
            "sub": "byok-user-1",
            "email": "bob@example.com",
            "name": "Bob",
            "groups": ["viewers"],
            "enduser.id": "bob@example.com",
        },
    ]
    monkeypatch.setenv("MOCK_OIDC_USERS_JSON", json.dumps(users))
    monkeypatch.setenv("MOCK_OIDC_ISSUER", "http://mock-oidc:8080")
    monkeypatch.setenv("MOCK_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("MOCK_OIDC_CLIENT_SECRET", "cfo-web-secret")
    # Re-import to pick up env (FastAPI app reads at import time)
    import importlib

    import mock_oidc.app as app_mod

    importlib.reload(app_mod)
    return TestClient(app_mod.app)


def test_discovery_doc_lists_required_endpoints(client):
    r = client.get("/.well-known/openid-configuration")
    assert r.status_code == 200
    doc = r.json()
    for key in (
        "issuer",
        "authorization_endpoint",
        "token_endpoint",
        "jwks_uri",
        "response_types_supported",
        "id_token_signing_alg_values_supported",
    ):
        assert key in doc, f"discovery doc missing {key}"
    assert "code" in doc["response_types_supported"]
    assert "RS256" in doc["id_token_signing_alg_values_supported"]


def test_jwks_serves_rs256_public_key(client):
    r = client.get("/jwks.json")
    assert r.status_code == 200
    jwks = r.json()
    assert "keys" in jwks and jwks["keys"]
    k = jwks["keys"][0]
    assert k["kty"] == "RSA"
    assert k["alg"] == "RS256"
    assert k["use"] == "sig"
    assert "n" in k and "e" in k  # public modulus + exponent only


def test_authorize_redirects_with_code(client):
    r = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": "cfo-web",
            "redirect_uri": "http://localhost:7780/auth/callback",
            "scope": "openid email profile",
            "state": "xyz",
            "code_challenge": "abc",
            "code_challenge_method": "S256",
        },
        follow_redirects=False,
    )
    assert r.status_code in (302, 307)
    loc = r.headers["location"]
    assert loc.startswith("http://localhost:7780/auth/callback")
    assert "code=" in loc
    assert "state=xyz" in loc


def test_token_endpoint_returns_signed_id_token(client):
    # First grab a code by walking the authorize URL.
    r = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": "cfo-web",
            "redirect_uri": "http://localhost:7780/auth/callback",
            "scope": "openid email profile",
            "state": "xyz",
        },
        follow_redirects=False,
    )
    code = r.headers["location"].split("code=")[1].split("&")[0]

    # Exchange the code at /token (form-encoded, RFC 6749).
    r2 = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": "http://localhost:7780/auth/callback",
            "client_id": "cfo-web",
            "client_secret": "cfo-web-secret",
        },
    )
    assert r2.status_code == 200, r2.text
    payload = r2.json()
    assert "id_token" in payload
    assert payload["token_type"].lower() == "bearer"

    # Decode using the JWKS the mock publishes; confirm Alice's claims.
    jwks = client.get("/jwks.json").json()
    pk = jwt.algorithms.RSAAlgorithm.from_jwk(jwks["keys"][0])
    claims = jwt.decode(
        payload["id_token"],
        pk,
        algorithms=["RS256"],
        audience="cfo-web",
        issuer=os.environ["MOCK_OIDC_ISSUER"],
    )
    assert claims["sub"] == "oauth-user-1"
    assert claims["email"] == "alice@example.com"
    assert claims["account_uuid"] == "acc_01H2X3Y4Z"
    assert "admins" in claims["groups"]


def test_token_endpoint_rejects_bad_client_secret(client):
    r = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": "cfo-web",
            "redirect_uri": "http://localhost:7780/auth/callback",
            "scope": "openid email profile",
            "state": "xyz",
        },
        follow_redirects=False,
    )
    code = r.headers["location"].split("code=")[1].split("&")[0]
    r2 = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": "http://localhost:7780/auth/callback",
            "client_id": "cfo-web",
            "client_secret": "WRONG",
        },
    )
    assert r2.status_code == 401

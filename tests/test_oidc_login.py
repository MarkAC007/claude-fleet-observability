"""OIDC login kickoff: /auth/login/oidc fetches Discovery, builds authorize URL
with PKCE + state, redirects 302/307, sets a short-lived signed state cookie.

(Renamed from /auth/login in M7; the bare /auth/login now serves the branded
HTML login page that links here.)"""

from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://localhost:7780/auth/callback")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    import importlib

    import cfo_web.app as app_mod

    importlib.reload(app_mod)
    return TestClient(app_mod.app)


@pytest.fixture()
def mock_discovery():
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


def test_login_redirects_to_authorize(client, mock_discovery):
    r = client.get("/auth/login/oidc", follow_redirects=False)
    assert r.status_code in (302, 307), r.status_code
    loc = r.headers["location"]
    parsed = urlparse(loc)
    assert parsed.netloc == "mock-oidc:8080"
    assert parsed.path == "/authorize"
    q = parse_qs(parsed.query)
    assert q["response_type"] == ["code"]
    assert q["client_id"] == ["cfo-web"]
    assert q["redirect_uri"] == ["http://localhost:7780/auth/callback"]
    assert "openid" in q["scope"][0]
    assert q["state"][0]
    assert q["code_challenge"][0]
    assert q["code_challenge_method"] == ["S256"]


def test_login_sets_state_cookie(client, mock_discovery):
    r = client.get("/auth/login/oidc", follow_redirects=False)
    set_cookie = r.headers.get("set-cookie", "")
    assert "cfo_oidc_state=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie

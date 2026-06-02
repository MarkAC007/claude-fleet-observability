"""SPA static-file serving in FastAPI.

`web/cfo_web/static/dist/` is mounted at `/` when the directory exists. The
mount must not interfere with `/auth/*` or `/api/*` route precedence.

Tests use a stub `dist/index.html` placed before the app is constructed. The
existing M2 e2e tests cover the auth flow; we only verify the SPA mount here.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


WEB_PKG = Path(__file__).resolve().parent.parent / "web" / "cfo_web"
STATIC_DIST = WEB_PKG / "static" / "dist"


@pytest.fixture
def app_with_stub_dist():
    STATIC_DIST.mkdir(parents=True, exist_ok=True)
    (STATIC_DIST / "index.html").write_text(
        "<!doctype html><html><body data-marker='cfo-spa-root'></body></html>"
    )
    os.environ.setdefault("CFO_SESSION_SECRET", "test-secret")
    # Reload the app so the lifespan-time mount sees the dist directory.
    import cfo_web.app as app_mod

    importlib.reload(app_mod)
    yield app_mod.app
    # Leave the stub in place — it's a known harmless artifact.


def test_spa_index_served_at_root(app_with_stub_dist):
    with TestClient(app_with_stub_dist) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "cfo-spa-root" in r.text


def test_api_routes_take_precedence(app_with_stub_dist):
    """A GET to /api/summary must NOT return the SPA HTML."""
    with TestClient(app_with_stub_dist) as client:
        r = client.get("/api/summary", headers={"x-auth-role": "viewer"})
        # Either a JSON 200 (with empty data) or a 5xx from the missing backend
        # — but never the SPA HTML.
        assert "cfo-spa-root" not in r.text


def test_auth_routes_take_precedence(app_with_stub_dist):
    with TestClient(app_with_stub_dist) as client:
        r = client.get("/auth/forward")
        # /auth/forward returns 401 without a session cookie — never SPA HTML.
        assert "cfo-spa-root" not in r.text
        assert r.status_code in (200, 401)

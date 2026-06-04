"""M7 step 8: FastAPI mounts /brand/* as StaticFiles, no auth required.

The Caddy `handle /brand/*` block reverse-proxies to web:8000/brand/* — so
the FastAPI app must serve that path under the same mount-point. Assets
must be reachable without a session cookie (login page renders for anon).
"""

from __future__ import annotations

import importlib
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    # Point the brand mount at a tmp dir with a known file so the test can
    # assert real bytes flow through without touching the production /app/brand.
    tmp = tempfile.mkdtemp(prefix="cfo-brand-")
    Path(tmp, "marker.svg").write_text("<svg id='brand-marker'/>")
    monkeypatch.setenv("CFO_BRAND_ASSETS_DIR", tmp)

    import cfo_web.app as app_mod

    importlib.reload(app_mod)
    return TestClient(app_mod.app)


def test_brand_static_serves_file_without_auth(client):
    resp = client.get("/brand/marker.svg")
    assert resp.status_code == 200, resp.text
    assert "brand-marker" in resp.text


def test_brand_static_returns_404_for_missing_file(client):
    resp = client.get("/brand/missing.svg")
    assert resp.status_code == 404


def test_brand_static_no_directory_listing(client):
    # StaticFiles must NOT expose a directory listing on /brand/.
    resp = client.get("/brand/")
    # 404 (no index) or 401 (auth) both prove "no public listing"; 200 fails.
    assert resp.status_code != 200 or "marker.svg" not in resp.text


def test_brand_directory_gitkeep_present_in_repo():
    """The default mount dir (`./brand/`) must exist on disk so a fresh
    compose-up has something to bind. .gitkeep keeps the dir tracked."""
    repo = Path(__file__).resolve().parent.parent
    assert (repo / "brand" / ".gitkeep").is_file()

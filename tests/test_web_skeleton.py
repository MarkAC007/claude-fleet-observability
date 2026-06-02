"""web/ skeleton: /healthz returns 200, /auth/forward returns 401 unauthenticated."""

from fastapi.testclient import TestClient

from cfo_web.app import app

client = TestClient(app)


def test_healthz_returns_200():
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_auth_forward_unauthenticated_returns_401():
    r = client.get("/auth/forward")
    assert r.status_code == 401

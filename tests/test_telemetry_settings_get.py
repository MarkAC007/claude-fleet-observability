"""M4 step 3 — GET /api/admin/telemetry-settings + admin gate.

Admins read the current source-of-truth row that drives managed-settings
generation. Members and viewers get 403 (don't hide admin surface existence
per DESIGN §5).
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")

    import cfo_web.app as app_mod
    import cfo_web.settings_store as ss_mod

    ss_mod.set_telemetry_settings_store(ss_mod.InMemoryTelemetrySettingsStore())
    ss_mod.set_redaction_rules_store(ss_mod.InMemoryRedactionRulesStore())
    importlib.reload(app_mod)

    return TestClient(app_mod.app)


def test_admin_can_get_telemetry_settings(client):
    resp = client.get(
        "/api/admin/telemetry-settings",
        headers={"X-Auth-Role": "admin"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Defaults from the dataclass.
    assert body["log_user_prompts"] is False
    assert body["log_tool_details"] is False
    assert body["log_tool_content"] is False
    # Default endpoint derives from env (#34); without CFO_OTLP_ENDPOINT or
    # CFO_PUBLIC_BASE_URL set in the test env, the default is the empty
    # string — operator hasn't configured a value yet.
    assert body["otlp_endpoint"] == ""
    assert body["otlp_protocol"] == "http/json"
    assert body["otlp_headers"] == ""


def test_member_gets_403_on_telemetry_settings(client):
    resp = client.get(
        "/api/admin/telemetry-settings",
        headers={"X-Auth-Role": "member"},
    )
    assert resp.status_code == 403, resp.text


def test_viewer_gets_403_on_telemetry_settings(client):
    resp = client.get(
        "/api/admin/telemetry-settings",
        headers={"X-Auth-Role": "viewer"},
    )
    assert resp.status_code == 403


def test_missing_role_header_gets_403(client):
    """No X-Auth-Role → defaults to viewer in _ctx_from_headers → 403."""
    resp = client.get("/api/admin/telemetry-settings")
    assert resp.status_code == 403


def test_no_raw_api_bodies_in_response(client):
    """Anti — response must NOT carry a raw-bodies toggle.

    DESIGN §9: raw bodies is compile-time gated, never a runtime toggle.
    """
    resp = client.get(
        "/api/admin/telemetry-settings",
        headers={"X-Auth-Role": "admin"},
    )
    body = resp.json()
    forbidden = ("raw_api_bodies", "raw_bodies", "log_raw", "log_raw_bodies")
    lower_keys = {k.lower() for k in body.keys()}
    bad = [k for k in forbidden if k in lower_keys]
    assert not bad, f"response surfaces raw-bodies toggle: {bad}"

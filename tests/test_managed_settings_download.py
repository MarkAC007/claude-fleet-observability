"""M4 step 6 — /api/admin/managed-settings/download?os=… returns the JSON blob.

`Content-Disposition: attachment; filename=managed-settings.json` so the
browser saves it instead of rendering. The body is the same JSON the
generator produces from the current `telemetry_settings` row.
"""

from __future__ import annotations

import importlib
import json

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
    from cfo_web.settings_store import TelemetrySettings

    ts_store = ss_mod.InMemoryTelemetrySettingsStore(
        initial=TelemetrySettings(
            log_user_prompts=True,
            otlp_endpoint="https://otel.acme.com",
            otlp_protocol="grpc",
            otlp_headers="Authorization=Bearer token-X",
        )
    )
    ss_mod.set_telemetry_settings_store(ts_store)
    ss_mod.set_redaction_rules_store(ss_mod.InMemoryRedactionRulesStore())
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


def test_admin_downloads_macos_json(client):
    resp = client.get(
        "/api/admin/managed-settings/download?os=macos",
        headers={"X-Auth-Role": "admin"},
    )
    assert resp.status_code == 200, resp.text
    cd = resp.headers.get("content-disposition", "")
    assert "attachment" in cd
    assert "managed-settings.json" in cd

    blob = json.loads(resp.content)
    env = blob["env"]
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "https://otel.acme.com"
    assert env["OTEL_EXPORTER_OTLP_PROTOCOL"] == "grpc"
    assert env["OTEL_EXPORTER_OTLP_HEADERS"] == "Authorization=Bearer token-X"
    assert env["OTEL_LOG_USER_PROMPTS"] == "1"


def test_admin_downloads_linux_and_windows_same_body(client):
    # Body is OS-independent — only install scripts differ.
    a = client.get(
        "/api/admin/managed-settings/download?os=linux",
        headers={"X-Auth-Role": "admin"},
    )
    b = client.get(
        "/api/admin/managed-settings/download?os=windows",
        headers={"X-Auth-Role": "admin"},
    )
    assert a.status_code == 200
    assert b.status_code == 200
    assert json.loads(a.content) == json.loads(b.content)


def test_unknown_os_returns_400(client):
    resp = client.get(
        "/api/admin/managed-settings/download?os=plan9",
        headers={"X-Auth-Role": "admin"},
    )
    assert resp.status_code in (400, 422)


def test_member_download_returns_403(client):
    resp = client.get(
        "/api/admin/managed-settings/download?os=macos",
        headers={"X-Auth-Role": "member"},
    )
    assert resp.status_code == 403

"""M4 step 8 — /api/admin/managed-settings.json (cc-agent reconciler URL).

Returns the same JSON the download endpoint returns, but with an `ETag`
header derived from a stable hash of the settings row so the future
cc-agent reconciler (M5/M6) can short-circuit unchanged pulls. Admin-only.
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

    ss_mod.set_telemetry_settings_store(ss_mod.InMemoryTelemetrySettingsStore())
    ss_mod.set_redaction_rules_store(ss_mod.InMemoryRedactionRulesStore())
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


def test_cc_agent_endpoint_returns_same_blob_as_download(client):
    download = client.get(
        "/api/admin/managed-settings/download?os=macos",
        headers={"X-Auth-Role": "admin"},
    )
    cc_agent = client.get(
        "/api/admin/managed-settings.json",
        headers={"X-Auth-Role": "admin"},
    )
    assert cc_agent.status_code == 200
    assert json.loads(download.content) == json.loads(cc_agent.content)


def test_cc_agent_endpoint_returns_etag(client):
    resp = client.get(
        "/api/admin/managed-settings.json",
        headers={"X-Auth-Role": "admin"},
    )
    etag = resp.headers.get("etag")
    assert etag, "missing ETag header"
    assert len(etag) >= 16  # opaque enough


def test_cc_agent_etag_changes_on_settings_update(client, monkeypatch):
    import cfo_web.settings_store as ss_mod
    from cfo_web.settings_store import TelemetrySettings

    a = client.get(
        "/api/admin/managed-settings.json",
        headers={"X-Auth-Role": "admin"},
    )
    etag_a = a.headers["etag"]

    ss_mod.get_telemetry_settings_store().update(
        TelemetrySettings(
            log_user_prompts=True,
            otlp_endpoint="https://otel.changed.example",
        ),
        actor_user_id=1,
    )

    b = client.get(
        "/api/admin/managed-settings.json",
        headers={"X-Auth-Role": "admin"},
    )
    etag_b = b.headers["etag"]
    assert etag_a != etag_b, "ETag must change when settings change"


def test_cc_agent_member_403(client):
    resp = client.get(
        "/api/admin/managed-settings.json",
        headers={"X-Auth-Role": "member"},
    )
    assert resp.status_code == 403

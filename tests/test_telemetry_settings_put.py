"""M4 step 4 — PUT /api/admin/telemetry-settings + audit_log.

Mutations are recorded as a single `audit_log` row with the action name,
the actor's user_id (from X-Auth-User-Id, injected by Caddy ForwardAuth),
and before/after JSON dumps. Non-admin PUT returns 403 without touching
either the row or the audit log.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client_and_stores(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")

    import cfo_web.app as app_mod
    import cfo_web.audit_log as audit_mod
    import cfo_web.settings_store as ss_mod

    ts_store = ss_mod.InMemoryTelemetrySettingsStore()
    rr_store = ss_mod.InMemoryRedactionRulesStore()
    audit_store = audit_mod.InMemoryAuditLogStore()

    ss_mod.set_telemetry_settings_store(ts_store)
    ss_mod.set_redaction_rules_store(rr_store)
    audit_mod.set_audit_log_store(audit_store)
    importlib.reload(app_mod)

    return TestClient(app_mod.app), ts_store, audit_store


VALID_PAYLOAD = {
    "log_user_prompts": True,
    "log_tool_details": True,
    "log_tool_content": False,
    "otlp_endpoint": "https://otel.acme.com",
    "otlp_protocol": "grpc",
    "otlp_headers": "Authorization=Bearer token-abc",
}


def test_admin_can_put_telemetry_settings(client_and_stores):
    client, ts_store, _ = client_and_stores
    resp = client.put(
        "/api/admin/telemetry-settings",
        json=VALID_PAYLOAD,
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "1"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["log_user_prompts"] is True
    assert body["log_tool_details"] is True
    assert body["log_tool_content"] is False
    assert body["otlp_endpoint"] == "https://otel.acme.com"
    assert body["otlp_protocol"] == "grpc"

    row = ts_store.get()
    assert row.log_user_prompts is True
    assert row.otlp_endpoint == "https://otel.acme.com"


def test_put_appends_audit_log_row(client_and_stores):
    client, _, audit_store = client_and_stores
    resp = client.put(
        "/api/admin/telemetry-settings",
        json=VALID_PAYLOAD,
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "7"},
    )
    assert resp.status_code == 200, resp.text

    rows = audit_store.list_all()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "telemetry_settings.update"
    assert row.actor_user_id == 7
    # before reflects the default; after reflects the payload.
    assert row.before_json["log_user_prompts"] is False
    assert row.after_json["log_user_prompts"] is True
    assert row.after_json["otlp_endpoint"] == "https://otel.acme.com"


def test_member_put_gets_403_no_audit(client_and_stores):
    client, ts_store, audit_store = client_and_stores
    resp = client.put(
        "/api/admin/telemetry-settings",
        json=VALID_PAYLOAD,
        headers={"X-Auth-Role": "member", "X-Auth-User-Id": "9"},
    )
    assert resp.status_code == 403
    # State unchanged.
    assert ts_store.get().log_user_prompts is False
    assert audit_store.list_all() == []


def test_put_rejects_invalid_protocol(client_and_stores):
    client, _, _ = client_and_stores
    bad = {**VALID_PAYLOAD, "otlp_protocol": "carrier-pigeon"}
    resp = client.put(
        "/api/admin/telemetry-settings",
        json=bad,
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "1"},
    )
    assert resp.status_code in (400, 422)


def test_put_rejects_raw_bodies_toggle(client_and_stores):
    """Anti — request body must not enable a raw-bodies runtime toggle.

    Either a 400/422 from a strict-schema rejection or a silent drop is
    acceptable; what's not acceptable is a corresponding field surfacing
    on the stored row.
    """
    client, ts_store, _ = client_and_stores
    bad = {**VALID_PAYLOAD, "log_raw_api_bodies": True, "raw_bodies": True}
    resp = client.put(
        "/api/admin/telemetry-settings",
        json=bad,
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "1"},
    )
    # Either rejected outright or accepted with the foreign keys silently dropped.
    if resp.status_code == 200:
        body = resp.json()
        for key in ("log_raw_api_bodies", "raw_bodies", "log_raw", "raw_api_bodies"):
            assert key not in body, f"response surfaces forbidden key: {key}"
    else:
        assert resp.status_code in (400, 422)

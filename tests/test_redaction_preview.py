"""M4 step 12 — /api/admin/redaction/preview.

Returns the rendered YAML overlay for the currently-active rules. No file
write, no audit row — preview is read-only.
"""

from __future__ import annotations

import importlib

import pytest
import yaml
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
    return TestClient(app_mod.app), rr_store, audit_store


def test_empty_preview_is_valid_yaml(client_and_stores):
    client, _, _ = client_and_stores
    resp = client.get(
        "/api/admin/redaction/preview",
        headers={"X-Auth-Role": "admin"},
    )
    assert resp.status_code == 200
    doc = yaml.safe_load(resp.text)
    assert isinstance(doc, dict)
    assert doc["processors"] == {}


def test_preview_reflects_active_rules(client_and_stores):
    client, rr_store, _ = client_and_stores
    rr_store.create(
        surface="cowork",
        action="drop",
        target_attr="prompt",
        pattern=None,
        created_by_user_id=1,
    )
    resp = client.get(
        "/api/admin/redaction/preview",
        headers={"X-Auth-Role": "admin"},
    )
    doc = yaml.safe_load(resp.text)
    assert len(doc["processors"]) == 1
    name = next(iter(doc["processors"]))
    assert name.startswith("attributes/")


def test_preview_does_not_audit(client_and_stores):
    client, _, audit_store = client_and_stores
    client.get(
        "/api/admin/redaction/preview",
        headers={"X-Auth-Role": "admin"},
    )
    assert audit_store.list_all() == []


def test_preview_member_403(client_and_stores):
    client, _, _ = client_and_stores
    resp = client.get(
        "/api/admin/redaction/preview",
        headers={"X-Auth-Role": "member"},
    )
    assert resp.status_code == 403


def test_preview_content_type_is_yaml(client_and_stores):
    client, _, _ = client_and_stores
    resp = client.get(
        "/api/admin/redaction/preview",
        headers={"X-Auth-Role": "admin"},
    )
    ct = resp.headers.get("content-type", "")
    assert "yaml" in ct or "text/plain" in ct

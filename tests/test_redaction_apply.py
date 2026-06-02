"""M4 step 13 — POST /api/admin/redaction/apply.

Writes the rendered overlay to `otel-collector/redaction-overlay.yaml`
under the bind mount, appends an audit_log row with the SHA-256 of the
rendered text, and returns `{sha256, pending_restart: true}`.

Operator must restart the collector for the new overlay to take effect —
DESIGN §9 "apply it on stack reload" (M4 does not auto-restart).
"""

from __future__ import annotations

import hashlib
import importlib
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient


REPO = Path(__file__).resolve().parent.parent


@pytest.fixture()
def client_and_stores(monkeypatch, tmp_path):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")

    # Sandbox the overlay path into tmp so the test doesn't write to the
    # repo's tracked file.
    overlay = tmp_path / "redaction-overlay.yaml"
    monkeypatch.setenv("CFO_REDACTION_OVERLAY_PATH", str(overlay))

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
    return TestClient(app_mod.app), rr_store, audit_store, overlay


def test_apply_writes_overlay_with_sha256(client_and_stores):
    client, rr_store, audit_store, overlay = client_and_stores
    rr_store.create(
        surface="cowork",
        action="drop",
        target_attr="prompt",
        pattern=None,
        created_by_user_id=1,
    )

    resp = client.post(
        "/api/admin/redaction/apply",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "5"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["pending_restart"] is True
    sha = body["sha256"]
    assert overlay.exists()
    text = overlay.read_text()
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == sha
    # The text round-trips through yaml.safe_load.
    doc = yaml.safe_load(text)
    assert isinstance(doc, dict)


def test_apply_appends_audit_row(client_and_stores):
    client, rr_store, audit_store, overlay = client_and_stores
    rr_store.create(
        surface="cowork",
        action="drop",
        target_attr="prompt",
        pattern=None,
        created_by_user_id=1,
    )
    client.post(
        "/api/admin/redaction/apply",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "5"},
    )
    rows = audit_store.list_all()
    applies = [r for r in rows if r.action == "redaction.apply"]
    assert len(applies) == 1
    assert applies[0].actor_user_id == 5
    assert applies[0].after_json["sha256"]
    assert applies[0].after_json["pending_restart"] is True


def test_apply_with_no_rules_writes_empty_overlay(client_and_stores):
    client, _, _, overlay = client_and_stores
    resp = client.post(
        "/api/admin/redaction/apply",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "5"},
    )
    assert resp.status_code == 200
    assert overlay.exists()
    doc = yaml.safe_load(overlay.read_text())
    assert doc["processors"] == {}


def test_apply_is_idempotent_under_same_rules(client_and_stores):
    client, rr_store, _, _ = client_and_stores
    rr_store.create(
        surface="cowork",
        action="drop",
        target_attr="prompt",
        pattern=None,
        created_by_user_id=1,
    )
    a = client.post(
        "/api/admin/redaction/apply",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "5"},
    ).json()
    b = client.post(
        "/api/admin/redaction/apply",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "5"},
    ).json()
    assert a["sha256"] == b["sha256"]


def test_apply_member_403_no_write(client_and_stores):
    client, _, _, overlay = client_and_stores
    resp = client.post(
        "/api/admin/redaction/apply",
        headers={"X-Auth-Role": "member"},
    )
    assert resp.status_code == 403
    assert not overlay.exists()

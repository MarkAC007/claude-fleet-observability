"""M4 step 10 — /api/admin/redaction/rules CRUD + audit_log.

Closed-set enums for `surface` and `action` keep user input out of the
rendered YAML. Every mutation appends an audit_log row.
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
    return TestClient(app_mod.app), rr_store, audit_store


VALID_RULE = {
    "surface": "cowork",
    "action": "drop",
    "target_attr": "prompt",
    "pattern": None,
}


def test_post_creates_rule_and_appends_audit(client_and_stores):
    client, rr_store, audit_store = client_and_stores
    resp = client.post(
        "/api/admin/redaction/rules",
        json=VALID_RULE,
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "11"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["id"] > 0
    assert body["surface"] == "cowork"
    assert body["action"] == "drop"
    assert body["target_attr"] == "prompt"
    assert body["active"] is True

    rows = rr_store.list_active()
    assert len(rows) == 1

    audits = audit_store.list_all()
    assert len(audits) == 1
    assert audits[0].action == "redaction_rules.create"
    assert audits[0].actor_user_id == 11
    assert audits[0].after_json["surface"] == "cowork"


def test_get_lists_active_rules(client_and_stores):
    client, _, _ = client_and_stores
    client.post(
        "/api/admin/redaction/rules",
        json=VALID_RULE,
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "11"},
    )
    client.post(
        "/api/admin/redaction/rules",
        json={**VALID_RULE, "action": "hash", "target_attr": "user.email"},
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "11"},
    )
    resp = client.get(
        "/api/admin/redaction/rules",
        headers={"X-Auth-Role": "admin"},
    )
    assert resp.status_code == 200
    rules = resp.json()["rules"]
    assert len(rules) == 2
    assert {r["action"] for r in rules} == {"drop", "hash"}


def test_delete_deactivates_and_audits(client_and_stores):
    client, rr_store, audit_store = client_and_stores
    created = client.post(
        "/api/admin/redaction/rules",
        json=VALID_RULE,
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "11"},
    ).json()
    rule_id = created["id"]
    resp = client.delete(
        f"/api/admin/redaction/rules/{rule_id}",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "22"},
    )
    assert resp.status_code == 204
    assert rr_store.list_active() == []

    actions = [a.action for a in audit_store.list_all()]
    assert "redaction_rules.create" in actions
    assert "redaction_rules.delete" in actions
    delete_row = next(
        a for a in audit_store.list_all() if a.action == "redaction_rules.delete"
    )
    assert delete_row.actor_user_id == 22
    assert delete_row.before_json["active"] is True
    assert delete_row.after_json["active"] is False


def test_invalid_action_rejected(client_and_stores):
    client, rr_store, audit_store = client_and_stores
    resp = client.post(
        "/api/admin/redaction/rules",
        json={**VALID_RULE, "action": "exfiltrate"},
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "11"},
    )
    assert resp.status_code in (400, 422)
    assert rr_store.list_all() == []
    assert audit_store.list_all() == []


def test_invalid_surface_rejected(client_and_stores):
    client, _, _ = client_and_stores
    resp = client.post(
        "/api/admin/redaction/rules",
        json={**VALID_RULE, "surface": "azure"},
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "11"},
    )
    assert resp.status_code in (400, 422)


def test_member_cannot_crud_rules(client_and_stores):
    client, _, audit_store = client_and_stores
    post = client.post(
        "/api/admin/redaction/rules",
        json=VALID_RULE,
        headers={"X-Auth-Role": "member"},
    )
    get = client.get("/api/admin/redaction/rules", headers={"X-Auth-Role": "member"})
    delete = client.delete(
        "/api/admin/redaction/rules/1", headers={"X-Auth-Role": "member"}
    )
    assert post.status_code == 403
    assert get.status_code == 403
    assert delete.status_code == 403
    assert audit_store.list_all() == []


def test_delete_nonexistent_returns_404(client_and_stores):
    client, _, _ = client_and_stores
    resp = client.delete(
        "/api/admin/redaction/rules/99999",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "11"},
    )
    assert resp.status_code == 404

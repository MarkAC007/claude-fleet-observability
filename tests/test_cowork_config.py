"""M4 step 9 — /api/admin/cowork-config.

Four copy-paste strings for the Anthropic admin console (REFERENCES §4):
endpoint, protocol, headers, resource_attributes.

DESIGN §6 hard constraint — `team` is INTENTIONALLY OMITTED from
`OTEL_RESOURCE_ATTRIBUTES` (it's per-user, comes from the Postgres
users.team join per §4). `deployment.environment=prod` is the only
attribute in the string for v1.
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
    from cfo_web.settings_store import TelemetrySettings

    ss_mod.set_telemetry_settings_store(
        ss_mod.InMemoryTelemetrySettingsStore(
            initial=TelemetrySettings(
                otlp_endpoint="https://otel.acme.com",
                otlp_protocol="http/json",
                otlp_headers="Authorization=Bearer cowork-secret",
            )
        )
    )
    ss_mod.set_redaction_rules_store(ss_mod.InMemoryRedactionRulesStore())
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


def test_admin_gets_four_cowork_strings(client):
    resp = client.get(
        "/api/admin/cowork-config",
        headers={"X-Auth-Role": "admin"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body.keys()) == {
        "endpoint",
        "protocol",
        "headers",
        "resource_attributes",
    }
    assert body["endpoint"] == "https://otel.acme.com"
    assert body["protocol"] == "http/json"
    assert body["headers"] == "Authorization=Bearer cowork-secret"


def test_resource_attributes_has_environment_prod(client):
    resp = client.get(
        "/api/admin/cowork-config",
        headers={"X-Auth-Role": "admin"},
    )
    ra = resp.json()["resource_attributes"]
    assert "deployment.environment=prod" in ra


def test_resource_attributes_omits_team(client):
    """Anti — DESIGN §4/§6: team comes from the Postgres join, not the OTLP attrs.

    A future code refactor that reads `team` from settings and tacks it
    onto `resource_attributes` would silently regress §4. Case-insensitive
    substring assertion blocks any future widening.
    """
    resp = client.get(
        "/api/admin/cowork-config",
        headers={"X-Auth-Role": "admin"},
    )
    ra = resp.json()["resource_attributes"].lower()
    assert (
        "team" not in ra
    ), f"Cowork OTEL_RESOURCE_ATTRIBUTES must NOT contain 'team'; got: {ra!r}"


def test_member_403(client):
    resp = client.get(
        "/api/admin/cowork-config",
        headers={"X-Auth-Role": "member"},
    )
    assert resp.status_code == 403


def test_viewer_403(client):
    resp = client.get(
        "/api/admin/cowork-config",
        headers={"X-Auth-Role": "viewer"},
    )
    assert resp.status_code == 403


def test_protocol_passes_through_grpc(client):
    import cfo_web.settings_store as ss_mod
    from cfo_web.settings_store import TelemetrySettings

    ss_mod.get_telemetry_settings_store().update(
        TelemetrySettings(otlp_protocol="grpc", otlp_endpoint="https://x"),
        actor_user_id=1,
    )
    resp = client.get(
        "/api/admin/cowork-config",
        headers={"X-Auth-Role": "admin"},
    )
    assert resp.json()["protocol"] == "grpc"

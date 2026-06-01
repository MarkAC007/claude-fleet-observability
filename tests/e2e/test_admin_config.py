"""M9 step 11 — admin config generators E2E.

Asserts that the two admin-config surfaces shipped in M4 are reachable
end-to-end through Caddy ForwardAuth + the admin role:

  * /api/admin/managed-settings/download?os={linux,macos,windows}
    returns a JSON blob whose `env` map keeps OTEL_LOG_USER_PROMPTS
    OFF by default (the §9 / §15-decision-#4 compliance posture);
  * /api/admin/cowork-config returns the four canonical Cowork-console
    fields (endpoint, protocol, headers, resource_attributes) so the
    'paste-ready' admin flow works without per-call tweaking.

The Anti is the implicit shape of the JSON: any future change that
flips a content-logging toggle on by default will trip this test before
it ships.
"""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.e2e


def _content_toggle_off(env: dict, key: str) -> bool:
    """A content-logging toggle counts as OFF when absent OR set to '0'."""
    if key not in env:
        return True
    val = str(env[key]).strip().lower()
    return val in ("0", "false", "off", "")


@pytest.mark.parametrize("os_param", ["linux", "macos", "windows"])
def test_managed_settings_download_keeps_content_logging_off(
    admin_session, live_url: str, os_param: str
) -> None:
    resp = admin_session.request.get(
        f"{live_url}/api/admin/managed-settings/download?os={os_param}"
    )
    assert resp.status == 200, resp.text()
    blob = resp.json()
    env = blob.get("env") or {}
    assert env, f"managed-settings env block missing; got {blob}"
    # The §9 compliance defaults — every content toggle stays OFF.
    for key in (
        "OTEL_LOG_USER_PROMPTS",
        "OTEL_LOG_TOOL_DETAILS",
        "OTEL_LOG_TOOL_CONTENT",
    ):
        assert _content_toggle_off(env, key), (
            f"OS={os_param}: {key}={env[key]!r} is not OFF; compliance default violated"
        )
    # OTLP endpoint should be present so the paste-into-managed-settings
    # flow actually ships somewhere.
    assert "OTEL_EXPORTER_OTLP_ENDPOINT" in env, env


def test_cowork_config_returns_four_canonical_fields(
    admin_session, live_url: str
) -> None:
    resp = admin_session.request.get(f"{live_url}/api/admin/cowork-config")
    assert resp.status == 200, resp.text()
    body = resp.json()
    for field in ("endpoint", "protocol", "headers", "resource_attributes"):
        assert field in body, f"cowork-config missing {field}; got {body}"
    # Cowork's resource_attributes string is constrained per DESIGN §4:
    # `team` MUST NOT be embedded (the source-of-truth is the users.team join).
    ra = body["resource_attributes"]
    assert "team=" not in ra, (
        f"cowork-config resource_attributes leaked a team=… string ({ra!r}); "
        "Anti from DESIGN §4 violated"
    )


def test_admin_endpoints_reject_viewer_role(live_url: str) -> None:
    """A request that does NOT carry the admin session (i.e. anonymous /
    bare viewer) must be refused by /api/admin/* — this is the role-gate
    that protects the config surfaces from non-admin visibility."""
    import httpx

    r = httpx.get(
        f"{live_url}/api/admin/managed-settings/download?os=linux",
        follow_redirects=False,
        timeout=5.0,
    )
    # Caddy + ForwardAuth = 401 for anonymous; web-direct = 403 for viewer.
    assert r.status_code in (401, 403), r.status_code

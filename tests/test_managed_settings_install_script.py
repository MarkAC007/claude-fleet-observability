"""M4 step 7 — install-script endpoint per OS.

Returns a one-liner-ish shell (bash for macOS/Linux) or PowerShell (Windows)
script that writes the JSON blob to the OS-specific path from REFERENCES §3
verbatim. Strict-mode flags + chmod/icacls so the secret-bearing file is
not world-readable.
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
                otlp_protocol="grpc",
                otlp_headers="Authorization=Bearer secret-X",
            )
        )
    )
    ss_mod.set_redaction_rules_store(ss_mod.InMemoryRedactionRulesStore())
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


def _get(client, os_):
    return client.get(
        f"/api/admin/managed-settings/install-script?os={os_}",
        headers={"X-Auth-Role": "admin"},
    )


def test_macos_install_script_contains_verbatim_path(client):
    resp = _get(client, "macos")
    assert resp.status_code == 200
    txt = resp.text
    # Verbatim from REFERENCES §3 — the path includes a space.
    assert "/Library/Application Support/ClaudeCode/managed-settings.json" in txt
    assert "set -euo pipefail" in txt
    assert "chmod" in txt  # secret file must be locked down
    # The JSON payload must be present in the script.
    assert '"OTEL_EXPORTER_OTLP_ENDPOINT"' in txt
    assert "https://otel.acme.com" in txt


def test_linux_install_script_contains_verbatim_path(client):
    resp = _get(client, "linux")
    assert resp.status_code == 200
    txt = resp.text
    assert "/etc/claude-code/managed-settings.json" in txt
    assert "set -euo pipefail" in txt
    assert "chmod" in txt


def test_windows_install_script_uses_program_files_path(client):
    resp = _get(client, "windows")
    assert resp.status_code == 200
    txt = resp.text
    assert r"C:\Program Files\ClaudeCode\managed-settings.json" in txt
    # PowerShell strict-mode equivalent.
    assert "$ErrorActionPreference" in txt
    # Lock-down: icacls or Set-Acl appears.
    assert ("icacls" in txt) or ("Set-Acl" in txt)


def test_windows_install_script_rejects_legacy_programdata_path(client):
    """Anti — REFERENCES §3 deprecates `C:\\ProgramData\\…` as of v2.1.75."""
    resp = _get(client, "windows")
    txt = resp.text
    assert r"C:\ProgramData\ClaudeCode" not in txt, (
        "deprecated ProgramData path must not appear in install scripts"
    )


def test_macos_content_type_is_shell(client):
    resp = _get(client, "macos")
    ct = resp.headers.get("content-type", "")
    # Plain text is acceptable; some browsers prefer application/x-sh.
    assert "text/" in ct or "x-sh" in ct or "application/octet-stream" in ct


def test_unknown_os_400(client):
    resp = _get(client, "haiku-os")
    assert resp.status_code in (400, 422)


def test_install_script_member_403(client):
    resp = client.get(
        "/api/admin/managed-settings/install-script?os=macos",
        headers={"X-Auth-Role": "member"},
    )
    assert resp.status_code == 403


def test_install_script_no_raw_bodies_key(client):
    """Anti — install scripts must never emit a RAW_API_BODIES env var."""
    for os_ in ("macos", "linux", "windows"):
        resp = _get(client, os_)
        txt = resp.text
        for forbidden in (
            "OTEL_LOG_RAW_API_BODIES",
            "OTEL_LOG_RAW_BODIES",
            "RAW_API_BODIES",
        ):
            assert forbidden not in txt, f"{os_}: {forbidden} leaked into script"

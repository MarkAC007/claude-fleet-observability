"""M4 end-to-end — drive the admin config-generators through the live stack.

Marked `pytest.mark.integration` like the M1/M2/M3 e2e tests; runs only via
`pytest -m integration`.

Flow:

  1. Bring up the stack (idempotent via scripts/start-cfo-server.sh).
  2. Log in as the bootstrap admin via /auth/local. (CFO_BOOTSTRAP_ADMIN_*
     must be set in the environment before stack-up — same env-var contract
     as the M2 test_e2e_oidc_login.py / test_local_login.py.)
  3. GET /api/admin/telemetry-settings → defaults.
  4. PUT updated settings → 200 + audit_log row.
  5. GET /api/admin/managed-settings/download?os=macos → JSON blob.
  6. GET /api/admin/managed-settings/install-script?os=linux → bash script.
  7. GET /api/admin/cowork-config → four strings, no `team=`.
  8. POST /api/admin/redaction/rules `drop / cowork / prompt`.
  9. GET /api/admin/redaction/preview → rendered YAML overlay.
 10. POST /api/admin/redaction/apply → overlay file written, audit_log row.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parent.parent
BASE = os.environ.get("CFO_PUBLIC_BASE_URL", "http://localhost:7780")


def _wait_healthz(timeout_s: int = 60) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(f"{BASE}/healthz", timeout=2.0)
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1.5)
    raise RuntimeError(f"healthz did not come up within {timeout_s}s")


def _exec_psql(sql: str) -> str:
    out = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "cfo",
            "-d",
            "cfo",
            "-At",
            "-c",
            sql,
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )
    return out.stdout.strip()


@pytest.fixture(scope="module", autouse=True)
def stack_up():
    env = os.environ.copy()
    env.setdefault("CFO_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
    env.setdefault("CFO_BOOTSTRAP_ADMIN_PASSWORD", "m4-e2e-secret")
    subprocess.run(
        ["bash", "scripts/start-cfo-server.sh"],
        cwd=REPO,
        env=env,
        check=True,
    )
    _wait_healthz()


def _admin_session() -> httpx.Client:
    client = httpx.Client(base_url=BASE, follow_redirects=True, timeout=10.0)
    r = client.post(
        "/auth/local",
        data={
            "email": os.environ.get("CFO_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com"),
            "password": os.environ.get("CFO_BOOTSTRAP_ADMIN_PASSWORD", "m4-e2e-secret"),
        },
    )
    assert r.status_code in (200, 302), f"/auth/local: {r.status_code} {r.text}"
    return client


def test_admin_can_get_and_put_settings():
    c = _admin_session()
    got = c.get("/api/admin/telemetry-settings")
    assert got.status_code == 200, got.text
    payload = got.json()
    new = {
        **payload,
        "log_user_prompts": True,
        "otlp_endpoint": "https://otel.acme.com",
    }
    put = c.put("/api/admin/telemetry-settings", json=new)
    assert put.status_code == 200, put.text


def test_admin_downloads_macos_managed_settings():
    c = _admin_session()
    r = c.get("/api/admin/managed-settings/download?os=macos")
    assert r.status_code == 200, r.text
    blob = json.loads(r.content)
    assert blob["env"]["CLAUDE_CODE_ENABLE_TELEMETRY"] == "1"


def test_admin_gets_linux_install_script_with_verbatim_path():
    c = _admin_session()
    r = c.get("/api/admin/managed-settings/install-script?os=linux")
    assert r.status_code == 200
    assert "/etc/claude-code/managed-settings.json" in r.text


def test_admin_cowork_config_omits_team():
    c = _admin_session()
    r = c.get("/api/admin/cowork-config")
    assert r.status_code == 200
    body = r.json()
    assert "deployment.environment=prod" in body["resource_attributes"]
    assert "team" not in body["resource_attributes"].lower()


def test_admin_redaction_create_preview_apply():
    c = _admin_session()
    created = c.post(
        "/api/admin/redaction/rules",
        json={
            "surface": "cowork",
            "action": "drop",
            "target_attr": "prompt",
            "pattern": None,
        },
    )
    assert created.status_code == 201, created.text

    preview = c.get("/api/admin/redaction/preview")
    assert preview.status_code == 200
    assert (
        "attributes/redact_m4_drop_" in preview.text
        or "redact_m4_drop_" in preview.text
    )

    apply = c.post("/api/admin/redaction/apply")
    assert apply.status_code == 200
    body = apply.json()
    assert body["pending_restart"] is True
    assert len(body["sha256"]) == 64

    # The overlay file landed on disk inside the otel-collector container.
    in_container = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "otel-collector",
            "cat",
            "/etc/otelcol/redaction-overlay.yaml",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert in_container.returncode == 0, in_container.stderr
    assert (
        "redact_m4_drop_" in in_container.stdout or "attributes" in in_container.stdout
    )


def test_audit_log_rows_present():
    # Allow any-order accumulation across the test sequence.
    rows = _exec_psql("SELECT action FROM audit_log ORDER BY at")
    actions = set(rows.splitlines())
    assert "telemetry_settings.update" in actions
    assert "redaction_rules.create" in actions
    assert "redaction.apply" in actions

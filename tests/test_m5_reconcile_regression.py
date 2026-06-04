"""M6 step 10 — M5 regression guard.

The M5 admin reconcile script (`bin/reconcile-skills.py`) calls into the
dashboard's `/api/skills/manifest` endpoint with the legacy shared
`CFO_AGENT_TOKEN`. M6 dual-pathed that auth check — this test re-runs the
M5 script against the live FastAPI app (uvicorn on an ephemeral port) and
asserts byte-identical output: the script downloads the bundled skill,
its SHA-256 matches the manifest, and the state file is written.

If this test fails, M6 broke the M5 admin's MDM-shipped workflow.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "bin" / "reconcile-skills.py"


def _free_port() -> int:
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_healthy(port: int, timeout: float = 5.0) -> None:
    import urllib.error
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/healthz", timeout=0.5
            ) as r:
                if r.status == 200:
                    return
        except (urllib.error.URLError, ConnectionError):
            pass
        time.sleep(0.05)
    raise RuntimeError(f"server on :{port} did not become healthy")


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def live_server(monkeypatch, tmp_path):
    """Boot the real FastAPI app + seed one approved mandatory skill."""

    import uvicorn

    monkeypatch.setenv("CFO_SESSION_SECRET", "test-secret")
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc.example/")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "x")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://localhost/auth/callback")
    monkeypatch.setenv("CFO_AGENT_TOKEN", "org-shared-token")

    # Build a one-skill bundle on disk so the content endpoint can serve it.
    bundle = tmp_path / "bundle"
    skill_dir = bundle / "mandatory" / "security-review"
    skill_dir.mkdir(parents=True)
    skill_md = b"---\nname: security-review\n---\nbody\n"
    helper = b"#!/bin/sh\necho hi\n"
    (skill_dir / "SKILL.md").write_bytes(skill_md)
    (skill_dir / "helper.sh").write_bytes(helper)
    manifest_yaml = (
        "skills:\n"
        "  - name: security-review\n"
        "    version: 1.0.0\n"
        "    requirement: mandatory\n"
        "    description: 'security review skill'\n"
    )
    (bundle / "manifest.yaml").write_text(manifest_yaml)
    monkeypatch.setenv("CFO_SKILL_BUNDLE_ROOT", str(bundle))

    # Reset in-memory stores so prior tests don't bleed in.
    from cfo_web import agent_tokens, skills_store, users

    agent_tokens.set_agent_token_store(agent_tokens.InMemoryAgentTokenStore())
    skills_store.set_skills_store(skills_store.InMemorySkillsRegistryStore())
    skills_store.set_optins_store(skills_store.InMemorySkillOptinsStore())
    users.set_user_store(users.InMemoryUserStore())

    from cfo_web.app import app

    # Re-seed the bundle explicitly — the FastAPI lifespan resolves SKILL_BUNDLE_ROOT
    # at module import time and prior tests may have frozen it on a no-such-dir path.
    from cfo_web.skill_bundle import load_bundle
    from cfo_web.skills import seed_bundle

    seed_bundle(skills_store.get_skills_store(), load_bundle(bundle))

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        _wait_healthy(port)
        # Seed the user the script will pass as --account-uuid.
        users.get_user_store().insert(
            oidc_subject="sub-mark",
            account_uuid="acc-mark",
            enduser_id=None,
            email="mark@example.com",
            email_normalized="mark@example.com",
            display_name="Mark",
            role="member",
        )
        yield f"http://127.0.0.1:{port}", skill_md, helper
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_m5_reconcile_script_works_against_dual_path_endpoint(live_server, tmp_path):
    base_url, skill_md, helper = live_server
    skills_dir = tmp_path / "user-skills"
    r = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--api-url",
            base_url,
            "--token",
            "org-shared-token",
            "--account-uuid",
            "acc-mark",
            "--skills-dir",
            str(skills_dir),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr or r.stdout

    # Byte-identical SHA-256 verification.
    written = (skills_dir / "security-review" / "SKILL.md").read_bytes()
    assert _sha256(written) == _sha256(skill_md)
    written_helper = (skills_dir / "security-review" / "helper.sh").read_bytes()
    assert _sha256(written_helper) == _sha256(helper)
    state = json.loads((skills_dir / ".cfo-reconcile.json").read_text())
    assert "security-review" in state["owned"]

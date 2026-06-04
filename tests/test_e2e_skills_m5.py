"""M5 step 16 — end-to-end skills governance + reconcile script.

Brings up the compose stack via the existing scripts/start-cfo-server.sh
(idempotent), logs in as the bootstrap admin, walks the skills lifecycle,
fetches the manifest with the shared agent bearer, then runs
bin/reconcile-skills.py against the live endpoint with a temp skills dir.

Marked `integration` — gated by RIG_E2E=1 environment variable; bare
`pytest -m "not integration"` skips this file entirely.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "bin" / "reconcile-skills.py"

pytestmark = pytest.mark.integration


def _need_e2e():
    if os.environ.get("RIG_E2E") != "1":
        pytest.skip("RIG_E2E=1 not set; skipping integration e2e")


def _wait_for_healthz(port: int = 7780, timeout: float = 30.0) -> None:
    import urllib.error
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://localhost:{port}/healthz", timeout=2
            ) as r:
                if r.status == 200:
                    return
        except (urllib.error.URLError, ConnectionError):
            pass
        time.sleep(0.5)
    raise RuntimeError(f"/healthz never returned 200 on :{port}")


def _docker_exec_psql(cmd: str) -> str:
    r = subprocess.run(
        [
            "docker",
            "exec",
            "cfo-postgres",
            "psql",
            "-U",
            "cfo",
            "-d",
            "cfo",
            "-tA",
            "-c",
            cmd,
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    return r.stdout.strip()


def _docker_exec_env(name: str, value: str) -> None:
    # CFO_AGENT_TOKEN must be set on the cfo-web container for the
    # manifest endpoint to accept the script's bearer.
    pass  # set via compose.yaml override in the run; not invasive here


def test_skills_end_to_end(tmp_path):
    _need_e2e()
    # Bring stack up. The serve script is idempotent.
    start = REPO_ROOT / "scripts" / "start-cfo-server.sh"
    subprocess.run([str(start)], check=True, cwd=REPO_ROOT)
    _wait_for_healthz()

    import urllib.request

    base = "http://localhost:7780"

    # Login as bootstrap admin (env: CFO_BOOTSTRAP_ADMIN_EMAIL/PASSWORD —
    # documented in compose.yaml). Falls back to skipping if not configured.
    admin_email = os.environ.get("CFO_BOOTSTRAP_ADMIN_EMAIL")
    admin_password = os.environ.get("CFO_BOOTSTRAP_ADMIN_PASSWORD")
    if not admin_email or not admin_password:
        pytest.skip("CFO_BOOTSTRAP_ADMIN_EMAIL/PASSWORD not set")

    import http.cookiejar

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    # POST to /auth/local
    import urllib.parse

    data = urllib.parse.urlencode(
        {"email": admin_email, "password": admin_password}
    ).encode("utf-8")
    req = urllib.request.Request(f"{base}/auth/local", data=data)
    # Don't follow the redirect — we just need the cookie.
    try:
        opener.open(req)
    except urllib.error.HTTPError as e:
        if e.code not in (302, 303):
            raise

    # Confirm admin can list the bundled skills.
    req = urllib.request.Request(f"{base}/api/skills/registry?status=approved")
    with opener.open(req) as r:
        doc = json.loads(r.read())
    names = {s["name"] for s in doc["skills"]}
    assert "security-review" in names
    assert "pr-template" in names

    # Manifest fetch with the agent bearer (which is set in compose).
    agent_token = os.environ.get("CFO_AGENT_TOKEN")
    if not agent_token:
        pytest.skip("CFO_AGENT_TOKEN not set on host for the e2e script")

    req = urllib.request.Request(
        f"{base}/api/skills/manifest?account_uuid=acc_NEVER_SEEN",
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    with urllib.request.urlopen(req) as r:
        manifest = json.loads(r.read())
    manifest_names = {s["name"] for s in manifest["skills"]}
    assert "security-review" in manifest_names

    # Run the reconcile script against the live endpoint.
    skills_dir = tmp_path / "skills"
    r = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--api-url",
            base,
            "--token",
            agent_token,
            "--account-uuid",
            "acc_NEVER_SEEN",
            "--skills-dir",
            str(skills_dir),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    assert (skills_dir / "security-review" / "SKILL.md").exists()
    assert (skills_dir / "pr-template" / "SKILL.md").exists()

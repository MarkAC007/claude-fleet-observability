"""M9 step 12 — skill submit/approve + reconcile golden path.

End-to-end through Caddy → web → skills router → reconcile-skills.py:

  1. Create a draft via POST /api/skills/registry.
  2. Submit → review via /registry/{id}/submit.
  3. Approve via /registry/{id}/approve.
  4. Run bin/reconcile-skills.py against the live manifest endpoint with
     the bundled CFO_AGENT_TOKEN; assert the reconciler exits 0.

The reconcile path will not find content for the new uploaded skill (M5's
admin POST shape doesn't ship file content — it tracks `manifest_json:
{files: []}`), but the script must still resolve the manifest endpoint
cleanly with the bearer + scope. The Anti is: 'approving a skill makes it
visible in the manifest reachable by the agent bearer'.

The reconciler is the load-bearing enforcement surface (DESIGN §7); if
the bearer can't authenticate to the manifest, governance has no teeth.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent.parent

pytestmark = pytest.mark.e2e


def _agent_token() -> str:
    """The org-shared CFO_AGENT_TOKEN baked into compose.yaml for dev/CI."""
    # docker compose ps -q --format json doesn't expose env; cheapest path
    # is to read it from the running web container.
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "web", "printenv", "CFO_AGENT_TOKEN"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    token = out.stdout.strip()
    assert token, "CFO_AGENT_TOKEN missing from the running web container"
    return token


def test_submit_approve_then_reconcile(
    admin_session, live_url: str, tmp_path
) -> None:
    # 1. Create a draft using a unique name so test re-runs don't collide.
    name = f"m9-e2e-skill-{int(time.time())}"
    create = admin_session.request.post(
        f"{live_url}/api/skills/registry",
        data={
            "name": name,
            "version": "0.1.0",
            "requirement": "recommended",
            "description": "M9 e2e probe skill",
        },
    )
    assert create.status == 201, create.text()
    skill_id = create.json()["id"]

    # 2. Submit
    submit = admin_session.request.post(
        f"{live_url}/api/skills/registry/{skill_id}/submit"
    )
    assert submit.status == 200, submit.text()
    assert submit.json()["status"] == "review"

    # 3. Approve
    approve = admin_session.request.post(
        f"{live_url}/api/skills/registry/{skill_id}/approve"
    )
    assert approve.status == 200, approve.text()
    assert approve.json()["status"] == "approved"

    # 4. Reconcile against the live manifest with the agent bearer.
    token = _agent_token()
    token_file = tmp_path / "agent.token"
    token_file.write_text(token)
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()

    result = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "bin" / "reconcile-skills.py"),
            "--api-url",
            live_url,
            "--token-file",
            str(token_file),
            "--account-uuid",
            "acc_01H2X3Y4Z",
            "--skills-dir",
            str(skills_dir),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, (
        f"reconcile-skills.py failed; stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    # Manifest fetch + ownership state file landed.
    state_file = skills_dir / ".cfo-reconcile.json"
    assert state_file.exists(), (
        f"reconciler ran but did not write {state_file}"
    )


def test_reconciler_rejects_bad_bearer(live_url: str, tmp_path) -> None:
    """Anti: a tampered bearer cannot drive a reconcile. Without this the
    governance enforcement is advisory only."""
    token_file = tmp_path / "agent.token"
    token_file.write_text("not-a-real-token-aaaaaaaaaaaaa")
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()

    result = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "bin" / "reconcile-skills.py"),
            "--api-url",
            live_url,
            "--token-file",
            str(token_file),
            "--account-uuid",
            "acc_01H2X3Y4Z",
            "--skills-dir",
            str(skills_dir),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode != 0

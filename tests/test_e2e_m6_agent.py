"""M6 step 24 — end-to-end cc-agent claim + reconcile against the live stack.

Brings up the compose stack via scripts/start-cfo-server.sh (idempotent),
logs in as bootstrap admin, exercises:

1. POST /api/agent/connect-code  → OTC
2. POST /api/agent/claim          → per-user bearer
3. GET  /api/skills/manifest with bearer + X-CC-Agent-Machine-Id
4. DELETE /api/agent/tokens/{id} (revoke)
5. Subsequent manifest call must be 401 (revoked bearer)

Marked `integration` — gated by RIG_E2E=1.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.integration


def _need_e2e():
    if os.environ.get("RIG_E2E") != "1":
        pytest.skip("RIG_E2E=1 not set; skipping integration e2e")


def _wait_for_healthz(port: int = 7780, timeout: float = 30.0) -> None:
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


def test_cc_agent_claim_and_revoke_end_to_end():
    _need_e2e()
    start = REPO_ROOT / "scripts" / "start-cfo-server.sh"
    subprocess.run([str(start)], check=True, cwd=REPO_ROOT)
    _wait_for_healthz()

    base = "http://localhost:7780"

    admin_email = os.environ.get("CFO_BOOTSTRAP_ADMIN_EMAIL")
    admin_password = os.environ.get("CFO_BOOTSTRAP_ADMIN_PASSWORD")
    if not admin_email or not admin_password:
        pytest.skip("CFO_BOOTSTRAP_ADMIN_EMAIL/PASSWORD not set")

    import http.cookiejar

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    data = urllib.parse.urlencode(
        {"email": admin_email, "password": admin_password}
    ).encode("utf-8")
    try:
        opener.open(urllib.request.Request(f"{base}/auth/local", data=data))
    except urllib.error.HTTPError as e:
        if e.code not in (302, 303):
            raise

    # 1. Issue OTC.
    req = urllib.request.Request(
        f"{base}/api/agent/connect-code",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(req) as r:
        code = json.loads(r.read())["code"]

    # 2. Claim the OTC (no auth needed).
    body = json.dumps(
        {
            "code": code,
            "machine_id": "e2e-mach",
            "machine_name": "e2e",
        }
    ).encode()
    req = urllib.request.Request(
        f"{base}/api/agent/claim",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        token = json.loads(r.read())["token"]

    # 3. Manifest with per-user bearer.
    req = urllib.request.Request(
        f"{base}/api/skills/manifest",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "e2e-mach",
        },
    )
    with urllib.request.urlopen(req) as r:
        assert r.status == 200

    # 4. Revoke via admin endpoint.
    with opener.open(f"{base}/api/agent/tokens") as r:
        tokens = json.loads(r.read())["tokens"]
    tid = next(t["id"] for t in tokens if t["machine_id"] == "e2e-mach")
    req = urllib.request.Request(f"{base}/api/agent/tokens/{tid}", method="DELETE")
    opener.open(req)

    # 5. Per-user bearer is rejected post-revoke.
    req = urllib.request.Request(
        f"{base}/api/skills/manifest",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "e2e-mach",
        },
    )
    try:
        urllib.request.urlopen(req)
        raise AssertionError("manifest must reject a revoked bearer")
    except urllib.error.HTTPError as e:
        assert e.code == 401
